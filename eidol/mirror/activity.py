"""Watches what you're doing on your computer (app + window/page title) so EIDOL can learn your days.
Works on Windows, macOS and Linux (Linux needs `xdotool` + `xprintidle` installed for full detail).

Stored only in data/journal on this computer. Turn off with ACTIVITY_TRACKING=false, or hit PAUSE in the UI.
Keyboard/mouse idle time doubles as presence when the ESP32 body isn't around.
"""
import threading
import time

from .. import system
from ..config import env_bool, env_int
from . import journal

_cur = {"app": None, "title": None, "start": None}
_lock = threading.Lock()


def idle_seconds() -> float:
    return system.idle_seconds()


def current() -> dict:
    with _lock:
        if not _cur["app"]:
            return {}
        return {"app": _cur["app"], "title": _cur["title"], "for_secs": int(time.time() - _cur["start"])}


def _flush(end: float):
    if _cur["app"] and _cur["start"]:
        secs = int(end - _cur["start"])
        if secs >= 10:
            journal.write({"type": "activity", "app": _cur["app"], "title": _cur["title"], "secs": secs})
    _cur.update(app=None, title=None, start=None)


def _loop():
    every = env_int("ACTIVITY_EVERY", 20)
    while True:
        try:
            now = time.time()
            idle = idle_seconds()
            with _lock:
                if journal.paused() or idle > 180:
                    _flush(now - (idle if idle > 180 else 0))
                else:
                    app, title = system.active_window()
                    if app and (app, title) != (_cur["app"], _cur["title"]):
                        _flush(now)
                        _cur.update(app=app, title=title, start=now)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(every)


def start():
    if env_bool("ACTIVITY_TRACKING", True):
        threading.Thread(target=_loop, daemon=True, name="activity").start()
