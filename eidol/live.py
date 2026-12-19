"""EIDOL's live senses and body: event bus, voice, presence, proactive speech, and the ESP32 body state."""
import datetime as dt
import json
import queue
import re
import subprocess
import threading
import time

from . import brain, reminders, system, tools
from .config import MIRROR, env, env_bool, env_int, name, state, update_state, user_name
from .mirror import activity, journal, reflect


# ============================== event bus (to the HUD) ==============================
class Bus:
    def __init__(self):
        self.subs: list[queue.Queue] = []
        self.lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q = queue.Queue(maxsize=200)
        with self.lock:
            self.subs.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)

    def emit(self, event_type: str, **data):
        with self.lock:
            for q in list(self.subs):
                try:
                    q.put_nowait({**data, "type": event_type})
                except queue.Full:
                    pass

    @property
    def listeners(self) -> int:
        return len(self.subs)


bus = Bus()


def muted() -> bool:
    return bool(state().get("muted"))


def set_muted(on: bool):
    update_state(muted=on)
    if on:
        voice.stop()
    bus.emit("muted", on=on)


# ============================== where are you talking from? ==============================
class Clients:
    """Tracks whether you're using EIDOL from another device (iPad/phone), so it speaks there, not here."""
    def __init__(self):
        self.remote_at = 0.0

    def remote_active(self) -> bool:
        return time.time() - self.remote_at < env_int("REMOTE_SPEAK_MIN", 20) * 60


clients = Clients()


# ============================== voice (the OS's own, offline) ==============================
class Voice:
    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()
        self.speaking = False

    @staticmethod
    def spoken_part(text: str) -> str:
        first = re.split(r"\n\s*\n", text.strip())[0]
        first = re.sub(r"```.*?```", "", first, flags=re.S)
        first = re.sub(r"`([^`]*)`", r"\1", first)
        first = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", first)
        first = re.sub(r"https?://\S+", "", first)
        first = re.sub(r"[*_#>|~]", "", first)
        if len(first) > 420:
            cut = first[:420]
            first = cut[:max(cut.rfind("."), cut.rfind("?"), cut.rfind("!")) + 1] or cut
        return first.strip()

    def say(self, text: str, whole: bool = False):
        """Speaks on the home computer. Blocks until finished (call from a thread)."""
        if muted() or not text:
            return
        spoken = text if whole else self.spoken_part(text)
        if not spoken:
            return
        self.stop()
        cmd = system.speak_command(spoken, env("VOICE", ""), env_int("VOICE_RATE", 185))
        if not cmd:
            return
        with self.lock:
            try:
                self.proc = subprocess.Popen(cmd, creationflags=system.NO_WINDOW)
            except (FileNotFoundError, OSError):
                return
            self.speaking = True
        bus.emit("speaking", on=True)
        try:
            self.proc.wait(timeout=120)
        except Exception:  # noqa: BLE001
            self.stop()
        with self.lock:
            self.speaking = False
            self.proc = None
        bus.emit("speaking", on=False)

    def say_async(self, text: str, whole: bool = False):
        threading.Thread(target=self.say, args=(text, whole), daemon=True).start()

    def stop(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()


voice = Voice()


# ============================== body (ESP32) state ==============================
class Body:
    def __init__(self):
        self.ui_mode = "idle"
        self.ui_at = 0.0
        self.attention_until = 0.0
        self.last_seen = 0.0
        self.agent_busy = lambda: False

    def connected(self) -> bool:
        return time.time() - self.last_seen < 15

    def set_ui(self, mode: str):
        self.ui_mode, self.ui_at = mode, time.time()

    def mode(self) -> str:
        if muted():
            return "muted"
        if voice.speaking:
            return "speaking"
        if time.time() < self.attention_until:
            return "attention"
        if self.agent_busy():
            return "thinking"
        if self.ui_mode in ("listening", "speaking") and time.time() - self.ui_at < 30:
            return self.ui_mode
        return "idle" if presence.present else "sleeping"

    def line(self) -> str:
        t = dt.datetime.now().strftime("%H:%M")
        if presence.present and presence.since:
            mins = int((time.time() - presence.since) // 60)
            return f"{t} here {mins // 60}h{mins % 60:02d}" if mins >= 60 else f"{t} here {mins}m"
        return f"{t} away"


body = Body()


# ============================== presence ==============================
class Presence:
    """Are you here? From the ESP32 radar if connected, otherwise from keyboard/mouse idle time."""

    def __init__(self):
        self.present = False
        self.since = None          # when the current presence/absence started
        self.radar = None          # last radar value
        self.radar_at = 0.0
        self.source = "idle"

    def report_radar(self, present: bool):
        self.radar, self.radar_at = present, time.time()

    def sense(self) -> bool:
        if self.radar is not None and time.time() - self.radar_at < 60:
            self.source = "radar"
            # radar says nobody, but the keyboard is busy -> still here
            return self.radar or activity.idle_seconds() < 60
        self.source = "idle"
        return activity.idle_seconds() < env_int("IDLE_AWAY_SECS", 300)

    def tick(self):
        now = time.time()
        here = self.sense()
        if self.since is None:
            self.present, self.since = here, now
            if here:
                proactive.on_arrival(0)   # only the first-of-the-day greeting can fire at startup
            return
        if here != self.present:
            away_for = now - self.since if here else 0
            self.present, self.since = here, now
            journal.write({"type": "presence", "state": "arrived" if here else "left", "source": self.source})
            bus.emit("presence", present=here)
            if here:
                proactive.on_arrival(away_for)


presence = Presence()


# ============================== proactive speech (with restraint) ==============================
PRO_FILE = MIRROR / "proactive.json"


class Proactive:
    """EIDOL speaks on its own only when it's worth it. It has a daily budget, a minimum gap,
    and it learns: every kind of interruption you wave off gets used less."""

    def __init__(self):
        self.lock = threading.Lock()
        self.session_long_done = False

    # ---- bookkeeping ----
    def _load(self) -> dict:
        try:
            d = json.loads(PRO_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            d = {}
        if d.get("day") != journal.today():
            d.update(day=journal.today(), count=0, night_done=False, morning_done=False)
        d.setdefault("types", {})
        d.setdefault("pending", {})
        return d

    def _save(self, d):
        PRO_FILE.write_text(json.dumps(d, indent=2), encoding="utf-8")

    def allowed(self, kind: str) -> bool:
        if muted() or journal.paused() or body.agent_busy() or voice.speaking:
            return False
        d = self._load()
        if d["count"] >= env_int("PROACTIVE_PER_DAY", 4):
            return False
        if time.time() - d.get("last_at", 0) < env_int("PROACTIVE_GAP_MIN", 45) * 60:
            return False
        t = d["types"].get(kind, {})
        if t.get("dismissed", 0) >= 3 and t.get("dismissed", 0) > 2 * t.get("welcome", 0):
            return False   # you've told it enough times you don't want this kind
        return True

    def feedback(self, pid: str, welcome: bool):
        with self.lock:
            d = self._load()
            kind = d["pending"].pop(pid, None)
            if kind:
                t = d["types"].setdefault(kind, {})
                t["welcome" if welcome else "dismissed"] = t.get("welcome" if welcome else "dismissed", 0) + 1
                self._save(d)
        journal.write({"type": "proactive_feedback", "id": pid, "welcome": welcome}, force=True)

    # ---- composing ----
    def _reminders_due(self) -> str:
        return "\n".join(f"- {r['text']} (due {r['due'].replace('T', ' ')})" for r in reminders.due_soon(24))

    def compose(self, kind: str, situation: str) -> str:
        who = user_name() or "the user"
        yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()
        ctx = [
            f"Now: {dt.datetime.now().strftime('%A %d %B, %I:%M %p')}.",
            f"Situation: {situation}",
            "Today so far:\n" + reflect.stats_text(reflect.day_stats()),
            reflect.routine(),
        ]
        mem = tools.load_memory()
        if mem:
            ctx.append("What you know about them:\n" + mem[-1500:])
        obs = reflect.observations()
        if obs:
            ctx.append("Patterns you've noticed:\n" + "\n".join(f"- {o}" for o in obs[-12:]))
        due = self._reminders_due()
        if due:
            ctx.append("Their reminders due by tomorrow:\n" + due)
        q = reflect.question_for_tomorrow(yesterday)
        if q and kind == "morning":
            ctx.append(f"Last night you wanted to ask: {q}")
        prompt = (f"You are {name()}, a quiet presence on {who}'s desk who knows them well. You may say ONE thing "
                  f"out loud right now, or stay silent.\n\n" + "\n\n".join(c for c in ctx if c) +
                  "\n\nRules: speak only if it's genuinely useful or kind right now (a deadline, a pattern worth "
                  "breaking, a well-earned break, a good question). Max 2 short sentences, natural spoken English "
                  "(Hinglish is fine if they use it). No greetings longer than 3 words. No lists. If nothing is "
                  "worth saying, reply exactly: SILENT")
        out = brain.complete([{"role": "user", "content": prompt}], temperature=0.7, max_tokens=120)
        out = out.strip().strip('"')
        return "" if (not out or out.upper().startswith("SILENT")) else out

    def fire(self, kind: str, situation: str, force: bool = False):
        def run():
            with self.lock:
                if not force and not self.allowed(kind):
                    return
                try:
                    text = self.compose(kind, situation)
                except Exception:  # noqa: BLE001
                    return
                if not text:
                    return
                pid = journal.new_id()
                d = self._load()
                d["count"] += 1
                d["last_at"] = time.time()
                d["pending"][pid] = kind
                t = d["types"].setdefault(kind, {})
                t["said"] = t.get("said", 0) + 1
                self._save(d)
            journal.write({"type": "proactive", "id": pid, "kind": kind, "text": text})
            body.attention_until = time.time() + 12
            remote = clients.remote_active()
            bus.emit("proactive", id=pid, kind=kind, text=text, speak_remote=remote)
            if not remote:
                voice.say(text, whole=True)
        threading.Thread(target=run, daemon=True).start()

    # ---- triggers ----
    def on_arrival(self, away_secs: float):
        self.session_long_done = False
        d = self._load()
        hour = dt.datetime.now().hour
        if not d.get("morning_done") and hour >= 5:
            d["morning_done"] = True
            self._save(d)
            self.fire("morning", "They just sat down for the first time today.")
        elif away_secs >= env_int("AWAY_MIN", 25) * 60:
            self.fire("arrival", f"They just came back after being away for {int(away_secs // 60)} minutes.")

    def tick(self):
        now = time.time()
        if presence.present and presence.since:
            here_min = (now - presence.since) / 60
            if here_min >= env_int("LONG_SESSION_MIN", 120) and not self.session_long_done:
                self.session_long_done = True
                self.fire("long_session", f"They have been at the desk without a break for {int(here_min)} minutes.")
            d = self._load()
            if (env_bool("MIRROR_ON", False) and dt.datetime.now().hour >= env_int("NIGHT_HOUR", 23)
                    and not d.get("night_done")):
                d["night_done"] = True
                self._save(d)
                threading.Thread(target=self._night, daemon=True).start()

    def _night(self):
        try:
            text = reflect.reflect_day()
        except Exception:  # noqa: BLE001
            return
        if not text:
            return
        summary = re.search(r"## Summary\s*(.+?)(\n##|\Z)", text, re.S)
        q = re.search(r"## Question for tomorrow\s*(.+?)(\n##|\Z)", text, re.S)
        line = (summary.group(1).strip().split(". ")[0] + ". ") if summary else ""
        situation = f"It's night. Your reflection on their day: {line} Your question: {q.group(1).strip() if q else ''}"
        self.fire("night", situation)


proactive = Proactive()


def announce_reminders():
    for r in reminders.pop_due():
        text = f"Reminder: {r['text']}"
        journal.write({"type": "reminder", "id": r["id"], "text": r["text"]})
        body.attention_until = time.time() + 20
        remote = clients.remote_active()
        bus.emit("reminder", id=r["id"], text=text, speak_remote=remote)
        threading.Thread(target=system.notify, args=(name(), r["text"]), daemon=True).start()
        if not remote:
            voice.say(text, whole=True)


def _loop():
    while True:
        try:
            announce_reminders()
        except Exception:  # noqa: BLE001
            pass
        try:
            presence.tick()
            proactive.tick()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(15)


def start():
    threading.Thread(target=_loop, daemon=True, name="presence").start()
