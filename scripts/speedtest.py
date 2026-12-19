"""EIDOL speed test (v16.1).

Measures how long you wait for the FIRST WORD of a reply and for the WHOLE reply:
  * the local brain (Ollama), cold and warm, with EIDOL's real prompt and tools
  * every free cloud brain that has a key in .env
  * the memory search and Whisper (voice), which run before a reply starts

Run it with speedtest.bat (Windows), speedtest.command (Mac) or `bash speedtest.sh` (Linux),
while EIDOL itself is closed or idle. Each cloud provider gets one short request (uses 1 of its free daily quota).
A copy of the report is saved in data/speedtest-<date>.txt so you can compare before/after changes.

Options:  --local-only   --cloud-only   --no-voice
"""
import datetime as dt
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

from eidol import brain, cloud  # noqa: E402
from eidol.config import DATA, env  # noqa: E402

QUESTION = "In two short sentences, what can you help me with today?"
LINES: list[str] = []


def say(line: str = "") -> None:
    print(line, flush=True)
    LINES.append(line)


def secs(ns) -> float:
    return (ns or 0) / 1e9


def real_prompt():
    """EIDOL's actual system prompt, tool list and per-message context, exactly as a chat would send them."""
    from eidol import tools as T
    from eidol.agent import context_note, system_prompt
    lb = brain.LocalBrain(list(T.TOOLS.values()))
    return system_prompt(), lb.tools, context_note([])


def timed_local(model: str, system: str, tools: list, user: str) -> dict:
    t0 = time.perf_counter()
    first = {"t": None}

    def tok(piece):
        if piece and first["t"] is None:
            first["t"] = time.perf_counter()
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user}]
    data = brain.chat_stream({"model": model, "messages": msgs, "tools": tools, "think": False,
                              "keep_alive": brain.keep_alive(), "options": brain.chat_options()}, tok)
    total = time.perf_counter() - t0
    st = data.get("stats") or {}
    called = data["message"].get("tool_calls") or []
    return {"first": (first["t"] - t0) if first["t"] else None, "total": total, "stats": st,
            "text": data["message"].get("content", ""), "calls": [c.get("function", {}).get("name") for c in called]}


def row(label: str, r: dict) -> None:
    st = r.get("stats") or {}
    fw = f"{r['first']:.2f}s" if r.get("first") is not None else ("tool call" if r.get("calls") else "—")
    extra = []
    if st.get("load_duration") and secs(st["load_duration"]) > 0.5:
        extra.append(f"loading {secs(st['load_duration']):.1f}s")
    if st.get("prompt_eval_count"):
        pe = secs(st.get("prompt_eval_duration"))
        rate = st["prompt_eval_count"] / pe if pe else 0
        extra.append(f"read {st['prompt_eval_count']} tokens at {rate:.0f}/s")
    if st.get("eval_count"):
        ev = secs(st.get("eval_duration"))
        rate = st["eval_count"] / ev if ev else 0
        extra.append(f"wrote {st['eval_count']} at {rate:.0f}/s")
    say(f"  {label:<34} first word {fw:>9}   whole reply {r['total']:6.2f}s   {' · '.join(extra)}")


def gpu_share(model: str):
    try:
        ps = requests.get(f"{brain.ollama_url()}/api/ps", timeout=3).json().get("models", [])
    except Exception:  # noqa: BLE001
        return None
    for m in ps:
        if m.get("name") == model or m.get("model") == model or m.get("name", "").split(":")[0] == model:
            size, vram = m.get("size") or 0, m.get("size_vram") or 0
            return round(100 * vram / size) if size else None
    return None


def test_local(system: str, tools: list, context: str) -> dict:
    out = {}
    model = brain.base_model()
    say(f"Local brain: {model}   CONTEXT={brain.ctx()}   KEEP_ALIVE={brain.keep_alive()}")
    try:
        installed = brain.models()
    except Exception:  # noqa: BLE001
        say("  x Ollama isn't running. Open the Ollama app (or run start.bat once), then run this again.")
        return out
    if not brain.has_model(model, installed):
        say(f"  x {model} isn't downloaded. Run start.bat once, or: ollama pull {model}")
        return out
    try:
        r0 = timed_local(model, "You are a helpful assistant.", [], "Say hi in one short sentence.")
        row("1. simple question (cold start)", r0)
        r1 = timed_local(model, system, tools, f"{context}\n\n{QUESTION}")
        row("2. EIDOL prompt, first time", r1)
        r2 = timed_local(model, system, tools, f"{context}\n\nAnd what's one thing you can't do?")
        row("3. EIDOL prompt, next message", r2)
        out.update(cold=r0, first=r1, warm=r2)
    except Exception as e:  # noqa: BLE001
        say(f"  x local test failed: {type(e).__name__}: {str(e)[:200]}")
        return out
    share = gpu_share(model)
    out["gpu"] = share
    if share is not None:
        say(f"  On the GPU: {share}% of the brain" + ("" if share >= 100 else "   <- the rest runs on the CPU (slow)"))
    return out


def test_cloud(system: str, tools: list, context: str) -> dict:
    res = {}
    on = cloud.enabled()
    say("Free cloud brains:")
    if not on:
        say("  none: no keys in .env yet (see the 'free cloud brains' part of .env for how to get them)")
        return res
    for p in on:
        t0 = time.perf_counter()
        first = {"t": None}

        def tok(piece, first=first):
            if piece and first["t"] is None:
                first["t"] = time.perf_counter()
        try:
            data = cloud.call_stream(p, system, [{"role": "user", "content": f"{context}\n\n{QUESTION}"}], tools, tok)
            total = time.perf_counter() - t0
            fw = (first["t"] - t0) if first["t"] else None
            res[p["id"]] = {"first": fw, "total": total}
            calls = data["message"].get("tool_calls") or []
            note = " (answered with a tool call)" if calls and fw is None else ""
            fws = f"{fw:.2f}s" if fw is not None else "—"
            say(f"  {p['label']:<20} {p['model']:<42} first word {fws:>7}   whole reply {total:5.2f}s{note}")
        except cloud.CloudSkip as e:
            res[p["id"]] = {"error": str(e)}
            say(f"  {p['label']:<20} {p['model']:<42} x {e}")
    return res


def test_memory() -> None:
    try:
        t0 = time.perf_counter()
        brain.embed(["speed test"], timeout=60)
        a = time.perf_counter() - t0
        t0 = time.perf_counter()
        brain.embed(["what did I do last week"], timeout=60)
        b = time.perf_counter() - t0
        where = "GPU" if env("EMBED_ON_GPU", "false").lower() in ("1", "true", "yes", "on") else "CPU"
        say(f"Memory search ({where}): first {a:.2f}s (includes loading), then {b:.2f}s per message")
    except Exception as e:  # noqa: BLE001
        say(f"Memory search: not available ({type(e).__name__}). EIDOL still works, using keyword search.")


def test_voice() -> None:
    from eidol import ears
    if not ears.available():
        say("Voice (Whisper): not installed. Typing works; voice is optional.")
        return
    try:
        import numpy as np
        t0 = time.perf_counter()
        m = ears.load()
        load = time.perf_counter() - t0
        audio = (np.random.default_rng(0).standard_normal(16000 * 3) * 0.01).astype(np.float32)
        t0 = time.perf_counter()
        list(m.transcribe(audio, language="en", beam_size=1)[0])
        tr = time.perf_counter() - t0
        say(f"Voice (Whisper {env('WHISPER_MODEL', 'small.en')} on {ears.device() or '?'}): "
            f"loads once in {load:.1f}s, 3 s of speech -> text in {tr:.2f}s")
    except Exception as e:  # noqa: BLE001
        say(f"Voice (Whisper): couldn't test ({type(e).__name__}: {str(e)[:120]})")


def verdict(local: dict, clouds: dict) -> None:
    say("")
    say("What this means:")
    warm = local.get("warm")
    if warm:
        fw = warm["first"] if warm["first"] is not None else warm["total"]
        if fw <= 3:
            say(f"  ✓ Local brain: first word in {fw:.1f}s on a normal message. That's the goal (under ~3-5 s).")
        else:
            say(f"  ! Local brain: first word in {fw:.1f}s on a normal message, slower than it should be.")
        if local.get("gpu") is not None and local["gpu"] < 100:
            say("  ! Part of the brain is on the CPU. Try, in this order: close games/Chrome/Blender; make sure .env has")
            say("    WHISPER_DEVICE=auto and EMBED_ON_GPU=false; quit Ollama from the tray and run start.bat again (it")
            say("    turns on Ollama's compact memory); then lower CONTEXT to 4096.")
        elif local.get("gpu") == 100 and brain.ctx() < 8192:
            say("  ✓ The whole brain fits on the GPU. You can try CONTEXT=8192 for longer memory and test again.")
        first = local.get("first")
        if first and warm and first["total"] > 2 * warm["total"] + 2:
            say("  i The first EIDOL message after starting is slower (it reads the prompt once). EIDOL now does that")
            say("    by itself when it starts, so your first real message should feel like the 'next message' line.")
    ok = [v for v in clouds.values() if "error" not in v]
    if ok:
        best = min((v["first"] for v in ok if v.get("first") is not None), default=None)
        if best is not None:
            say(f"  ✓ Cloud: fastest first word {best:.1f}s. Pick 'Auto' in the Model menu to use it first.")
    bad = {k: v for k, v in clouds.items() if "error" in v}
    if bad:
        say("  ! Some cloud brains failed (see the x lines). A bad key: copy it again into .env. 'model not found':")
        say("    set <NAME>_MODEL in .env to the provider's current free model. Auto skips failing ones by itself.")


def main(argv: list[str]) -> int:
    say(f"EIDOL speed test · {dt.datetime.now():%Y-%m-%d %H:%M}")
    try:
        from eidol import hardware
        g, v = hardware._gpu()
        say(f"GPU: {g or 'none found'}{f' ({v} GB)' if v else ''}")
    except Exception:  # noqa: BLE001
        pass
    say("")
    system, tools, context = real_prompt()
    say(f"EIDOL's prompt: about {len(system) // 4} tokens of instructions + {len(json.dumps(tools)) // 4} of tools "
        f"({len(tools)} tools). Ollama keeps these cached between messages.")
    say("")
    local, clouds = {}, {}
    if "--cloud-only" not in argv:
        local = test_local(system, tools, context)
        say("")
        test_memory()
        if "--no-voice" not in argv:
            test_voice()
        say("")
    if "--local-only" not in argv:
        clouds = test_cloud(system, tools, context)
    verdict(local, clouds)
    out = DATA / f"speedtest-{dt.datetime.now():%Y%m%d-%H%M}.txt"
    try:
        out.write_text("\n".join(LINES) + "\n", encoding="utf-8")
        print(f"\nSaved: {out}")
    except OSError:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
