"""Reflection: EIDOL looks back at your days and slowly forms a picture of who you are.

- day_stats():      hard numbers from the journal (time per app, first/last seen, conversations)
- reflect_day():    the local model writes a short reflection -> data/days/YYYY-MM-DD.md
                    and proposes "observations" (patterns about you) -> data/mirror/observations.md
- routine():        when you're usually active, from the last 14 days
Observations are EIDOL's guesses, clearly marked, and you can delete any of them in the UI.
"""
import collections
import datetime as dt
import re
import threading

from .. import brain
from ..config import DAYS, MIRROR, name, user_name
from . import journal

OBS = MIRROR / "observations.md"
_lock = threading.Lock()


def _fmt(secs: int) -> str:
    h, m = divmod(int(secs) // 60, 60)
    return f"{h}h {m}m" if h else f"{m}m"


def day_stats(day: str | None = None) -> dict:
    day = day or journal.today()
    recs = journal.read_day(day)
    apps = collections.Counter()
    titles = collections.Counter()
    times, turns, arrivals = [], [], 0
    for r in recs:
        times.append(r["t"])
        if r["type"] == "activity":
            apps[r["app"]] += r["secs"]
            if r.get("title") and r["title"] != "(private page)":
                titles[f"{r['app']}: {r['title']}"] += r["secs"]
        elif r["type"] == "turn":
            turns.append(r)
        elif r["type"] == "presence" and r.get("state") == "arrived":
            arrivals += 1
    return {
        "day": day, "active_secs": sum(apps.values()),
        "apps": apps.most_common(8), "pages": titles.most_common(8),
        "first": min(times)[11:16] if times else None, "last": max(times)[11:16] if times else None,
        "conversations": [(t["user"], t["reply"]) for t in turns], "arrivals": arrivals,
    }


def stats_text(s: dict) -> str:
    lines = [f"Day: {s['day']} ({dt.date.fromisoformat(s['day']).strftime('%A')})"]
    if s["first"]:
        lines.append(f"First/last activity: {s['first']} – {s['last']}. Active on the computer: {_fmt(s['active_secs'])}.")
    if s["apps"]:
        lines.append("Time by app: " + ", ".join(f"{a} {_fmt(v)}" for a, v in s["apps"]))
    if s["pages"]:
        lines.append("Top pages/windows: " + "; ".join(f"{p} ({_fmt(v)})" for p, v in s["pages"][:6]))
    if s["conversations"]:
        lines.append(f"Talked to {name()} {len(s['conversations'])} times. They asked about: " +
                     " | ".join(u[:90] for u, _ in s["conversations"][:15]))
    return "\n".join(lines)


def day_context(day: str | None = None) -> str:
    try:
        day = journal.valid_day(day or journal.today())
    except ValueError as e:
        return str(e)
    s = day_stats(day)
    txt = stats_text(s)
    f = DAYS / f"{day}.md"
    if f.exists():
        txt += "\n\nReflection written that night:\n" + f.read_text(encoding="utf-8")
    return txt if (s["first"] or f.exists()) else f"I have no record of {day}."


def routine(days_back: int = 14) -> str:
    hours = collections.Counter()
    weekdays = collections.Counter()
    apps = collections.Counter()
    seen_days = 0
    for i in range(1, days_back + 1):
        d = (dt.date.today() - dt.timedelta(days=i)).isoformat()
        recs = journal.read_day(d)
        if not recs:
            continue
        seen_days += 1
        for r in recs:
            if r["type"] == "activity":
                hours[int(r["t"][11:13])] += r["secs"]
                weekdays[dt.date.fromisoformat(d).strftime("%a")] += r["secs"]
                apps[r["app"]] += r["secs"]
    if seen_days < 3:
        return ""
    top_hours = sorted(h for h, _ in hours.most_common(5))
    return (f"Over the last {seen_days} days they were usually active around "
            f"{', '.join(f'{h:02d}:00' for h in top_hours)}; most used: "
            f"{', '.join(a for a, _ in apps.most_common(5))}; busiest days: "
            f"{', '.join(d for d, _ in weekdays.most_common(3))}.")


def observations() -> list[str]:
    if not OBS.exists():
        return []
    return [l[2:].strip() for l in OBS.read_text(encoding="utf-8").splitlines() if l.startswith("- ")]


def delete_observation(index: int) -> bool:
    with _lock:
        obs = observations()
        if 0 <= index < len(obs):
            obs.pop(index)
            OBS.write_text("".join(f"- {o}\n" for o in obs), encoding="utf-8")
            return True
    return False


def _add_observations(new: list[str]):
    with _lock:
        obs = observations()
        low = {o.lower()[:60] for o in obs}
        for n in new:
            n = n.strip(" -•*").strip()
            if 12 < len(n) < 240 and n.lower()[:60] not in low:
                obs.append(n)
        OBS.write_text("".join(f"- {o}\n" for o in obs[-60:]), encoding="utf-8")


def reflect_day(day: str | None = None) -> str:
    day = day or journal.today()
    s = day_stats(day)
    if not s["first"]:
        return ""
    who = user_name() or "the user"
    prev = "\n".join(f"- {o}" for o in observations()[-25:]) or "(none yet)"
    prompt = f"""You are {name()}, {who}'s personal AI. You are writing your private end-of-day reflection about {who}.
Data from {who}'s day:
{stats_text(s)}

{routine()}

Patterns you already believe about {who}:
{prev}

Write in this exact format, plain and honest, no flattery:
## Summary
2-4 sentences: what {who} actually spent the day on.
## Worth noticing
1-3 bullets: anything unusual compared to their routine, progress, or avoidance.
## Question for tomorrow
One short, genuinely useful question to ask {who}.
## New observations
0-3 bullets of NEW durable patterns about {who} (habits, interests, work style). Only if the data clearly
supports it. Write each as a short factual sentence. Write "none" if nothing new."""
    text = brain.complete([{"role": "user", "content": prompt}], temperature=0.4, max_tokens=700)
    if not text:
        return ""
    (DAYS / f"{day}.md").write_text(f"# {day}\n\n{text}\n", encoding="utf-8")
    m = re.search(r"## New observations\s*(.*)", text, re.S | re.I)
    if m:
        bullets = [l for l in m.group(1).splitlines() if l.strip().startswith(("-", "*", "•"))]
        _add_observations([b for b in bullets if "none" not in b.lower()[:8]])
    try:
        from . import recall
        recall.add([("reflection", day, text)])
    except Exception:  # noqa: BLE001
        pass
    return text


def question_for_tomorrow(day: str) -> str:
    f = DAYS / f"{day}.md"
    if not f.exists():
        return ""
    m = re.search(r"## Question for tomorrow\s*(.+?)(\n##|\Z)", f.read_text(encoding="utf-8"), re.S)
    return m.group(1).strip() if m else ""


def catch_up():
    """Reflect on any past day that has a journal but no reflection yet."""
    for d in journal.days():
        if d < journal.today() and not (DAYS / f"{d}.md").exists():
            try:
                reflect_day(d)
            except Exception:  # noqa: BLE001
                return


def catch_up_async():
    threading.Thread(target=catch_up, daemon=True).start()
