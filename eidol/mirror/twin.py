"""The twin: EIDOL speaking AS you, not to you.

Before training it imitates your style from examples of your own messages.
After train.command it runs on your fine-tuned brain, which learned your writing for real.
"""
from .. import brain, tools
from ..config import name, state, user_name
from . import reflect, whatsapp


def _who() -> str:
    return user_name() or "the user"


def twin_system() -> str:
    who = _who()
    return (f"You are {who}'s eidolon: a mirror of how {who} writes and talks. Reply exactly as {who} would — "
            f"same language mix (Hindi/English/Hinglish), slang, spelling, emoji use, punctuation and length. "
            f"Output only the message, nothing else.")


def _model() -> str:
    s = state()
    if s.get("twin_model") and s.get("mirror_has_twin"):
        return s["twin_model"]
    return brain.active_model()


def _style_block() -> str:
    samples = whatsapp.style_samples()
    if not samples:
        return ""
    return "\n\nReal messages " + _who() + " has written (copy this style):\n" + "\n".join(f"- {s}" for s in samples)


def reply(situation: str, message: str = "") -> str:
    trained = bool(state().get("mirror_has_twin"))
    sys = twin_system() + ("" if trained else _style_block())
    user = f"Chat:\n{message}\n\nWhat to say: {situation}" if message else f"What to say: {situation}"
    return brain.complete([{"role": "system", "content": sys}, {"role": "user", "content": user}],
                          model=_model(), temperature=0.8, max_tokens=300)


def chat(history: list[dict]) -> str:
    """Talk to your digital twin. history: [{"role": "user"|"assistant", "content": ...}]"""
    who = _who()
    mem = tools.load_memory()
    obs = reflect.observations()
    sys = (f"You are {who}'s digital twin, built by {name()} from {who}'s own conversations, habits and writing. "
           f"Speak in first person AS {who}: their opinions, their way of talking, their memories. Keep replies "
           f"short like a real chat. If you don't know something about {who}'s life, say you're not sure rather "
           f"than inventing it.")
    if mem:
        sys += f"\n\nThings you (as {who}) know about yourself:\n{mem[-1500:]}"
    if obs:
        sys += "\n\nYour habits:\n" + "\n".join(f"- {o}" for o in obs[-12:])
    if not state().get("mirror_has_twin"):
        sys += _style_block()
    return brain.complete([{"role": "system", "content": sys}] + history[-16:], model=_model(),
                          temperature=0.8, max_tokens=400)
