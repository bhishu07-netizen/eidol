"""Turns your life with EIDOL into training data. This is how EIDOL becomes yours.

Two kinds of examples:
  1. behaviour  — real conversations with EIDOL (including its tool use). 👍 replies are kept as-is,
                  ✏️ corrected replies use YOUR correction, 👎 replies are thrown away.
                  -> the brain learns how YOU want things done, in the tone you like.
  2. twin       — your own WhatsApp messages with the chat before them as context.
                  -> the brain learns to write like you.

Run:  python -m eidol.mirror.dataset        (prints counts, writes data/training/train.jsonl + valid.jsonl)
"""
import json
import random
import sys

from .. import tools as T
from ..config import TRAINING, env_bool, env_int
from . import journal, whatsapp
from .twin import twin_system

MIN_EXAMPLES = 30


def _tool_specs():
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                              "parameters": t["schema"]}} for t in T.TOOLS.values()]


def _convert_trace(trace: list) -> list:
    out = []
    for m in trace:
        if m["role"] == "assistant":
            msg = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                msg["tool_calls"] = [{"type": "function", "function": {"name": c["function"]["name"],
                                                                       "arguments": c["function"].get("arguments", {})}}
                                     for c in m["tool_calls"]]
            out.append(msg)
        elif m["role"] == "tool":
            out.append({"role": "tool", "content": (m.get("content") or "")[:1500]})
    return out


def behaviour_examples() -> tuple[list[dict], dict]:
    include_unrated = env_bool("TRAIN_ON_UNRATED", True)
    ex, info = [], {"turns": 0, "liked": 0, "corrected": 0, "disliked": 0, "unrated_used": 0}
    specs = None
    for t in journal.all_turns():
        if t.get("mode") != "agent" or not t.get("reply"):
            continue
        info["turns"] += 1
        rating, corr = t.get("rating", 0), (t.get("correction") or "").strip()
        if rating < 0 and not corr:
            info["disliked"] += 1
            continue
        if rating > 0:
            info["liked"] += 1
        if corr:
            info["corrected"] += 1
        if rating == 0 and not corr:
            if not include_unrated or t["reply"] in ("Stopped.",) or t["reply"].startswith("I've taken a lot"):
                continue
            info["unrated_used"] += 1
        trace = _convert_trace(t.get("trace") or [])
        if not trace or trace[-1]["role"] != "assistant" or trace[-1].get("tool_calls"):
            trace.append({"role": "assistant", "content": t["reply"]})
        if corr:
            trace[-1] = {"role": "assistant", "content": corr}
        system = (t.get("system") or "")[:6000]
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": t["user"]}] + trace
        item = {"messages": msgs}
        if any(m.get("tool_calls") for m in trace):
            specs = specs or _tool_specs()
            item["tools"] = specs
        weight = 2 if (rating > 0 or corr) else 1   # liked/corrected examples count double
        ex.extend([item] * weight)
        # training only learns each example's LAST message, so also teach the tool decisions along the way
        head = len(msgs) - len(trace)
        for j in [j for j, m in enumerate(trace) if m.get("tool_calls")][:3]:
            ex.append({"messages": msgs[:head + j + 1], "tools": item["tools"]})
    return ex, info


def twin_examples(limit: int) -> tuple[list[dict], dict]:
    raw, info = whatsapp.examples(limit)
    sys_ = twin_system()
    ex = [{"messages": [{"role": "system", "content": sys_},
                        {"role": "user", "content": f"Chat with {e['chat']}:\n{e['context']}\n\nReply as me."},
                        {"role": "assistant", "content": e["reply"]}]} for e in raw]
    return ex, info


def twin_feedback_examples() -> list[dict]:
    """Twin-mode replies you approved or rewrote in your own words: the best twin data there is."""
    sys_ = twin_system()
    out = []
    for t in journal.all_turns():
        if t.get("mode") != "twin":
            continue
        target = (t.get("correction") or "").strip() or (t["reply"] if t.get("rating", 0) > 0 else "")
        if not target:
            continue
        hist = "\n".join(f"{'Them' if m['role'] == 'user' else 'Me'}: {m['content']}" for m in (t.get("trace") or []))
        ctx = (hist + "\n" if hist else "") + f"Them: {t['user']}"
        out.extend([{"messages": [{"role": "system", "content": sys_},
                                  {"role": "user", "content": f"Chat:\n{ctx}\n\nReply as me."},
                                  {"role": "assistant", "content": target}]}] * 3)
    return out


def counts() -> dict:
    b, binfo = behaviour_examples()
    tw, tinfo = twin_examples(env_int("TWIN_MAX", 600))
    tw += twin_feedback_examples()
    total = len(b) + len(tw)
    return {"behaviour": len(b), "twin": len(tw), "total": total, "min": MIN_EXAMPLES,
            "ready": total >= MIN_EXAMPLES, **{f"b_{k}": v for k, v in binfo.items()},
            "twin_files": tinfo["files"], "twin_problem": tinfo["problem"]}


def build() -> dict:
    b, binfo = behaviour_examples()
    tw, tinfo = twin_examples(env_int("TWIN_MAX", 600))
    tw += twin_feedback_examples()
    allx = b + tw
    random.Random(42).shuffle(allx)
    n_valid = max(1, len(allx) // 20) if len(allx) >= 20 else 0
    valid, train = allx[:n_valid], allx[n_valid:]
    TRAINING.mkdir(parents=True, exist_ok=True)
    data_dir = TRAINING / "data"
    data_dir.mkdir(exist_ok=True)
    with (data_dir / "train.jsonl").open("w", encoding="utf-8") as f:
        for x in train:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    with (data_dir / "valid.jsonl").open("w", encoding="utf-8") as f:
        for x in (valid or train[:2]):
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    return {"train": len(train), "valid": len(valid), "behaviour": len(b), "twin": len(tw),
            "ready": len(allx) >= MIN_EXAMPLES, **binfo, "twin_problem": tinfo["problem"]}


if __name__ == "__main__":
    r = build()
    print(json.dumps(r))
    sys.exit(0 if r["ready"] else 3)
