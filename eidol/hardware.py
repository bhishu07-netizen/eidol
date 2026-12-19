"""Check this computer and suggest which models will run well on it.

Rough rule: a model needs about 1.15 x its download size in memory.
If that fits the GPU's VRAM, it runs fast. If it only fits GPU + RAM, it runs
but slower. Otherwise it is too big for this machine.
"""
import platform
import shutil
import subprocess

import psutil

# Curated models. "tools" = works with EIDOL's tool calls (read files, draw, search).
CATALOG = [
    {"model": "llama3.2:3b", "label": "Light", "size": 2.0, "tools": True},
    {"model": "qwen3:4b-instruct", "label": "Quick", "size": 2.5, "tools": True},
    {"model": "gemma3:4b", "label": "Vision", "size": 3.3, "tools": True},
    {"model": "qwen2.5:7b", "label": "Solid", "size": 4.7, "tools": True},
    {"model": "qwen3:8b", "label": "Balanced", "size": 5.2, "tools": True},
    {"model": "deepseek-r1:8b", "label": "Reasoner", "size": 5.2, "tools": False},
    {"model": "qwen3:14b", "label": "Smart", "size": 9.3, "tools": True},
    {"model": "qwen3:30b-instruct", "label": "Biggest", "size": 18.0, "tools": True},
]
OVERHEAD = 1.15
SLOW_OK_MAX_GB = 6.0   # "smartest" only counts slow models up to about 8B, so replies stay usable


def _gpu():
    """(name, vram_gb) of the first NVIDIA GPU, or (None, 0)."""
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
        name, mib = [p.strip() for p in out[0].split(",")]
        return name, round(int(mib) / 1024, 1)
    except Exception:  # noqa: BLE001
        return None, 0.0


def detect() -> dict:
    ram = round(psutil.virtual_memory().total / 1024**3, 1)
    gpu, vram = _gpu()
    unified = platform.system() == "Darwin"          # Apple Silicon shares RAM with the GPU
    if unified:
        vram = round(ram * 0.6, 1)
        gpu = gpu or "Apple GPU (shared memory)"
    free = shutil.disk_usage(".").free / 1024**3
    return {"ram_gb": ram, "gpu": gpu, "vram_gb": vram, "disk_free_gb": round(free, 1)}


def rate(size_gb: float, hw: dict) -> str:
    need = size_gb * OVERHEAD
    if need <= hw["vram_gb"] * 0.9:
        return "fast"
    if need <= hw["vram_gb"] + hw["ram_gb"] * 0.6:
        return "slow"
    return "too_big"


def recommend(hw: dict | None = None, installed: list[str] | None = None) -> dict:
    hw = hw or detect()
    rows = []
    for c in CATALOG:
        r = rate(c["size"], hw)
        rows.append({**c, "speed": r, "fits": r != "too_big", "need_gb": round(c["size"] * OVERHEAD, 1)})
    usable = [r for r in rows if r["fits"] and r["tools"]]
    fastest = max((r for r in usable if r["speed"] == "fast"), key=lambda r: r["size"], default=None)
    comfy = [r for r in usable if r["speed"] == "fast" or r["size"] <= SLOW_OK_MAX_GB]
    smartest = max(comfy, key=lambda r: r["size"], default=None)
    return {"hardware": hw, "rows": rows,
            "fastest": fastest and fastest["model"], "smartest": smartest and smartest["model"]}


def hint_text(rec: dict) -> str:
    hw = rec["hardware"]
    gpu = hw["gpu"] or "no NVIDIA GPU"
    return (f"Your PC: {gpu} ({hw['vram_gb']} GB), {hw['ram_gb']} GB RAM. "
            f"Fastest: {rec['fastest'] or 'none'}. Smartest that runs: {rec['smartest'] or 'none'}.")
