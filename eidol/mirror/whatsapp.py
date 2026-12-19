"""Reads WhatsApp "Export chat" .txt files so EIDOL can learn how YOU write.

Put exports in imports/whatsapp/ (WhatsApp > chat > ⋮/More > Export chat > Without media).
Your messages are the training targets; the messages before them are the context.
Who "you" are is taken from TWIN_NAMES in .env (comma separated, as your name appears in exports),
or USER_NAME.
"""
import random
import re
from pathlib import Path

from ..config import IMPORTS, env, user_name

LINE = re.compile(
    r"^\[?(\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}),?\s+(\d{1,2}[:.]\d{2}(?:[:.]\d{2})?\s?(?:[ap]\.?\s?m\.?)?)\]?\s*(?:-|–)?\s*"
    r"([^:]{1,60}?):\s(.*)$", re.I)
SKIP = re.compile(r"(<media omitted>|image omitted|video omitted|audio omitted|sticker omitted|gif omitted|"
                  r"document omitted|this message was deleted|you deleted this message|<this message was edited>|"
                  r"messages and calls are end-to-end encrypted|missed voice call|missed video call|null)", re.I)


def my_names() -> list[str]:
    names = [n.strip().lower() for n in env("TWIN_NAMES", "").split(",") if n.strip()]
    if not names and user_name():
        names = [user_name().lower()]
    return names


def parse(path: Path) -> list[tuple[str, str]]:
    msgs: list[list[str]] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.replace("\u202f", " ").replace("\u200e", "").replace("\u200f", "").strip()
        m = LINE.match(line)
        if m:
            msgs.append([m.group(3).strip(), m.group(4).strip()])
        elif msgs and line:
            msgs[-1][1] += "\n" + line
    return [(s, t) for s, t in msgs if t and not SKIP.search(t)]


def is_me(sender: str, names: list[str]) -> bool:
    s = sender.lower()
    return any(s == n or s.startswith(n) or n.startswith(s) for n in names)


def examples(max_examples: int = 3000) -> tuple[list[dict], dict]:
    names = my_names()
    out, info = [], {"files": 0, "my_messages": 0, "problem": ""}
    files = sorted((IMPORTS / "whatsapp").glob("*.txt"))
    info["files"] = len(files)
    if files and not names:
        info["problem"] = "Set USER_NAME or TWIN_NAMES in .env so I know which messages are yours."
        return [], info
    for f in files:
        msgs = parse(f)
        others = {s for s, _ in msgs if not is_me(s, names)}
        chat_name = ", ".join(sorted(others))[:60] or f.stem
        i = 0
        while i < len(msgs):
            if is_me(msgs[i][0], names):
                j = i
                block = []
                while j < len(msgs) and is_me(msgs[j][0], names):
                    block.append(msgs[j][1])
                    j += 1
                info["my_messages"] += len(block)
                ctx = msgs[max(0, i - 8):i]
                target = "\n".join(block)
                if ctx and len(target) <= 600:
                    convo = "\n".join(f"{'Me' if is_me(s, names) else s}: {t}" for s, t in ctx)
                    out.append({"chat": chat_name, "context": convo, "reply": target})
                i = j
            else:
                i += 1
    random.Random(7).shuffle(out)
    return out[:max_examples], info


def style_samples(n: int = 25) -> list[str]:
    ex, _ = examples(1000)
    samples = [e["reply"] for e in ex if 3 < len(e["reply"]) < 200]
    return samples[:n]
