"""After training: make sure the new brain still works before EIDOL switches to it.
Usage: python -m eidol.mirror.verify <model-name>  -> exit 0 if healthy."""
import sys

from .. import brain, tools as T
from ..agent import system_prompt


def check(model: str) -> list[str]:
    problems = []
    specs = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                              "parameters": t["schema"]}} for t in T.TOOLS.values()]
    sys_ = system_prompt([])
    r = brain.chat_raw({"model": model, "stream": False, "think": False, "tools": specs,
                        "messages": [{"role": "system", "content": sys_},
                                     {"role": "user", "content": "List the files in my home folder."}]})
    if not r.get("message", {}).get("tool_calls"):
        problems.append("it stopped using tools (asked to list files, it didn't call a tool)")
    txt = brain.complete([{"role": "system", "content": sys_}, {"role": "user", "content": "Hey, who are you?"}],
                         model=model, max_tokens=120)
    if len(txt) < 5:
        problems.append("it gave an empty answer to a simple question")
    elif len(set(txt.split())) < 4:
        problems.append(f"its answer looks broken: {txt[:80]!r}")
    return problems


if __name__ == "__main__":
    probs = check(sys.argv[1])
    if probs:
        print("FAILED: " + "; ".join(probs))
        sys.exit(1)
    print("OK")
