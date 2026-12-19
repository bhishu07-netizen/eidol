"""Becoming you: fine-tune EIDOL's brain on your own data, entirely on your own computer.

Picks the best way your hardware can do it:
  Apple Silicon Mac  -> MLX            (fast, uses the unified memory)
  NVIDIA GPU         -> PyTorch + QLoRA (fast; on small GPUs like a 4 GB RTX 3050 it trains a smaller brain,
                                         and steps down automatically if it runs out of memory)
  anything else      -> PyTorch on CPU  (Intel / Ryzen / AMD laptops: slow — run it overnight — small brain)

Steps: dataset -> LoRA training -> merge -> import into Ollama as eidol-me:vN -> health check -> switch.
Run with train.bat / train.sh / train.command, or:  <venv python> -m eidol.mirror.train
"""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import requests

from .. import brain, system
from ..config import ROOT, TRAINING, env, env_int, state, update_state
from . import dataset, verify

MLX_BASES = {"qwen3:4b": "mlx-community/Qwen3-4B-4bit", "qwen3:8b": "mlx-community/Qwen3-8B-4bit",
             "qwen3:14b": "mlx-community/Qwen3-14B-4bit"}
SIZES_B = {"qwen3:0.6b": 0.6, "qwen3:1.7b": 1.7, "qwen3:4b": 4, "qwen3:8b": 8, "qwen3:14b": 14}
BIN = Path(sys.executable).parent


def say(msg):
    print(f"\n\033[1;36m> {msg}\033[0m", flush=True)


def run(cmd: list, **kw) -> int:
    print("  $ " + " ".join(str(c) for c in cmd), flush=True)
    return subprocess.call([str(c) for c in cmd], **kw)


def pip(*pkgs, index: str | None = None) -> int:
    cmd = [sys.executable, "-m", "pip", "install", "-q", *pkgs]
    if index:
        cmd += ["--index-url", index]
    return run(cmd)


def ollama_bin() -> str:
    cands = [shutil.which("ollama"), "/usr/local/bin/ollama", "/opt/homebrew/bin/ollama",
             "/Applications/Ollama.app/Contents/Resources/ollama",
             os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")]
    for c in cands:
        if c and os.path.exists(c):
            return c
    raise SystemExit("Can't find the ollama command. Is Ollama installed?")


def vram_gb() -> float:
    m = re.search(r",\s*(\d+)\s*MiB", system.nvidia_gpu())
    return int(m.group(1)) / 1024 if m else 0.0


# ======================================================================== the plan
def plans() -> list[dict]:
    """Training options for this machine, best first. Each: backend, hf model, ollama template model, flags."""
    base = brain.base_model()
    if env("MIRROR_BASE"):
        return [{"backend": env("MIRROR_BACKEND", "cpu"), "hf": env("MIRROR_BASE"), "ollama": base, "four_bit": False,
                 "max_len": 2048}]
    if sys.platform == "darwin" and platform.machine() == "arm64":
        ram = system.ram_gb()
        o = base if not (base == "qwen3:8b" and ram < 16) else "qwen3:4b"
        o = o if not (o == "qwen3:14b" and ram < 32) else "qwen3:8b"
        return [{"backend": "mlx", "hf": MLX_BASES.get(o, MLX_BASES["qwen3:4b"]), "ollama": o}]
    out = []
    v = vram_gb()
    if v:
        if v >= 20:
            out.append({"ollama": base, "four_bit": False, "max_len": 4096})
        if v >= 10:
            out.append({"ollama": "qwen3:8b", "four_bit": True, "max_len": 3072})
        if v >= 3.5:
            out.append({"ollama": "qwen3:4b", "four_bit": True, "max_len": 1024 if v < 6 else 2048})
            out.append({"ollama": "qwen3:1.7b", "four_bit": True, "max_len": 2048 if v < 6 else 3072})
        out.append({"ollama": "qwen3:0.6b", "four_bit": False, "max_len": 2048})
        for p in out:
            p["backend"] = "cuda"
    cpu_model = "qwen3:1.7b" if system.ram_gb() >= 14 else "qwen3:0.6b"
    out.append({"backend": "cpu", "ollama": cpu_model, "four_bit": False, "max_len": 1024})
    if cpu_model != "qwen3:0.6b":
        out.append({"backend": "cpu", "ollama": "qwen3:0.6b", "four_bit": False, "max_len": 1024})
    for p in out:
        p.setdefault("hf", hf_name(p["ollama"]))
    return out


def hf_name(ollama_model: str) -> str:
    size = ollama_model.split(":")[1].upper()          # "1.7b" -> "1.7B"
    return f"Qwen/Qwen3-{size}"


# ======================================================================== backends
def train_mlx(p: dict, n_train: int) -> Path | None:
    if pip("mlx-lm[train]") != 0:
        return None
    lora = [str(BIN / "mlx_lm.lora")] if (BIN / "mlx_lm.lora").exists() else [sys.executable, "-m", "mlx_lm", "lora"]
    fuse = [str(BIN / "mlx_lm.fuse")] if (BIN / "mlx_lm.fuse").exists() else [sys.executable, "-m", "mlx_lm", "fuse"]

    def helptext(cmd):
        try:
            return subprocess.run(cmd + ["--help"], capture_output=True, text=True, timeout=120).stdout
        except Exception:  # noqa: BLE001
            return ""
    adapters, fused = TRAINING / "adapters", TRAINING / "fused"
    shutil.rmtree(adapters, ignore_errors=True)
    shutil.rmtree(fused, ignore_errors=True)
    h = helptext(lora)
    iters = max(100, min(env_int("TRAIN_ITERS", n_train * 2), 1200))
    cmd = lora + ["--model", p["hf"], "--train", "--data", TRAINING / "data", "--iters", iters, "--batch-size", 1,
                  "--num-layers", env_int("TRAIN_LAYERS", 8), "--adapter-path", adapters]
    for flag, val in (("--mask-prompt", None), ("--grad-checkpoint", None), ("--learning-rate", "1e-5"),
                      ("--max-seq-length", "4096"), ("--steps-per-report", "10")):
        if flag in h:
            cmd += [flag] + ([val] if val else [])
    if run(cmd) != 0:
        return None
    fh = helptext(fuse)
    fcmd = fuse + ["--model", p["hf"], "--adapter-path", adapters, "--save-path", fused]
    if "--de-quantize" in fh:
        fcmd.append("--de-quantize")
    elif "--dequantize" in fh:
        fcmd.append("--dequantize")
    else:
        fcmd[fcmd.index(p["hf"])] = hf_name(p["ollama"])
    return fused if run(fcmd) == 0 else None


_torch_ready = {}


def ensure_torch(cuda: bool) -> bool:
    key = "cuda" if cuda else "cpu"
    if key in _torch_ready:
        return _torch_ready[key]
    try:
        import torch  # noqa: F401
        have_cuda = torch.cuda.is_available()
    except ImportError:
        have_cuda = None
    if have_cuda is None or (cuda and not have_cuda):
        idx = "https://download.pytorch.org/whl/cu124" if cuda else (
            None if sys.platform in ("win32", "darwin") else "https://download.pytorch.org/whl/cpu")
        say(f"Installing PyTorch ({'with NVIDIA GPU support' if cuda else 'CPU'}), one time, ~{'2.5 GB' if cuda else '200 MB'}…")
        if pip("--upgrade", "torch", index=idx) != 0:
            _torch_ready[key] = False
            return False
    pkgs = ["transformers>=4.56", "peft>=0.13", "accelerate>=0.34", "safetensors"]
    if cuda:
        pkgs.append("bitsandbytes>=0.43")
    _torch_ready[key] = pip(*pkgs) == 0
    return _torch_ready[key]


def train_torch(p: dict, n_train: int) -> Path | None:
    cuda = p["backend"] == "cuda"
    if not ensure_torch(cuda):
        return None
    fused = TRAINING / "fused"
    shutil.rmtree(fused, ignore_errors=True)
    shutil.rmtree(TRAINING / "adapters", ignore_errors=True)
    max_steps = env_int("TRAIN_STEPS", 400 if cuda else 250)
    cmd = [sys.executable, "-m", "eidol.mirror.train_torch", "--model", p["hf"], "--data", TRAINING / "data",
           "--out", fused, "--device", "cuda" if cuda else "cpu", "--max-len", p["max_len"], "--max-steps", max_steps]
    if p.get("four_bit"):
        cmd.append("--four-bit")
    env_ = {**os.environ, "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True", "PYTHONUTF8": "1"}
    return fused if run(cmd, cwd=ROOT, env=env_) == 0 and (fused / "config.json").exists() else None


# ======================================================================== into Ollama
def modelfile(source: Path, template_from: str) -> str:
    r = requests.post(f"{brain.ollama_url()}/api/show", json={"model": template_from}, timeout=30)
    r.raise_for_status()
    info = r.json()
    lines = [f"FROM {source}"]
    if info.get("template"):
        lines.append(f'TEMPLATE """{info["template"]}"""')
    for p in (info.get("parameters") or "").splitlines():
        p = " ".join(p.split())
        if p:
            lines.append(f"PARAMETER {p}")
    return "\n".join(lines) + "\n"


def create(name: str, source: Path, template_from: str, quantize: bool) -> bool:
    mf = TRAINING / "Modelfile"
    mf.write_text(modelfile(source, template_from), encoding="utf-8")
    cmd = [ollama_bin(), "create", name, "-f", str(mf)]
    if quantize:
        cmd[2:2] = ["-q", "q4_K_M"]
    return run(cmd) == 0


def to_gguf(fused: Path) -> Path | None:
    say("Converting to GGUF with llama.cpp (one-time setup)…")
    lc = TRAINING / "llama.cpp"
    if not (lc / "convert_hf_to_gguf.py").exists():
        z = TRAINING / "llama.cpp.zip"
        try:
            with requests.get("https://codeload.github.com/ggml-org/llama.cpp/zip/refs/heads/master", stream=True,
                              timeout=60) as r:
                r.raise_for_status()
                with z.open("wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            with zipfile.ZipFile(z) as zf:
                top = zf.namelist()[0].split("/")[0]
                zf.extractall(TRAINING)
            shutil.rmtree(lc, ignore_errors=True)
            (TRAINING / top).rename(lc)
            z.unlink()
        except Exception as e:  # noqa: BLE001
            print(f"  couldn't download llama.cpp: {e}")
            return None
    pip("gguf", "sentencepiece", "protobuf", "transformers>=4.56")
    sys.path.insert(0, str(lc / "gguf-py"))
    out = TRAINING / "eidol-f16.gguf"
    env_ = {**os.environ, "PYTHONPATH": str(lc / "gguf-py"), "PYTHONUTF8": "1"}
    if run([sys.executable, lc / "convert_hf_to_gguf.py", fused, "--outfile", out, "--outtype", "f16"], env=env_) != 0:
        return None
    return out


def install(name: str, fused: Path, template_from: str) -> bool:
    if create(name, fused, template_from, True) or create(name, fused, template_from, False):
        return True
    gguf = to_gguf(fused)
    ok = bool(gguf) and (create(name, gguf, template_from, True) or create(name, gguf, template_from, False))
    if gguf and gguf.exists():
        gguf.unlink()
    return ok


# ======================================================================== main
def main():
    t0 = time.time()
    say("1/6  Building your dataset")
    stats = dataset.build()
    print(json.dumps(stats, indent=2))
    if stats.get("twin_problem"):
        print("  ! " + stats["twin_problem"])
    if not stats["ready"]:
        raise SystemExit(f"\nNot enough yet: {stats['train'] + stats['valid']} examples, need {dataset.MIN_EXAMPLES}.\n"
                         "Talk to EIDOL more (rate replies with thumbs/teach), or drop WhatsApp exports into "
                         "imports/whatsapp/.")

    gpu = system.nvidia_gpu()
    say(f"2/6  Your machine: {system.os_label()}, {system.ram_gb()} GB RAM" + (f", GPU {gpu}" if gpu else ", no NVIDIA GPU"))
    options = plans()
    for i, p in enumerate(options):
        print(f"  option {i + 1}: {p['backend'].upper():4}  {p['hf']}" + ("  (4-bit)" if p.get("four_bit") else ""))

    fused, chosen = None, None
    for p in options:
        say(f"3/6  Teaching {p['hf']} who you are on {p['backend'].upper()} (this is the long part)")
        if p["backend"] == "cpu":
            print("  No usable GPU for training, so this runs on the processor. Expect hours; leave it overnight.")
        if not brain.has_model(p["ollama"]):
            run([ollama_bin(), "pull", p["ollama"]])          # we reuse its chat template
        fused = train_mlx(p, stats["train"]) if p["backend"] == "mlx" else train_torch(p, stats["train"])
        if fused:
            chosen = p
            break
        print("  That didn't fit or failed. Trying the next option…")
    if not fused:
        raise SystemExit("Training failed on every option. Close other apps (especially games/Chrome) and retry.")

    say("4/6  Installing the new brain into Ollama")
    version = state().get("mirror_version", 0) + 1
    name = f"eidol-me:v{version}"
    if not install(name, fused, chosen["ollama"]):
        raise SystemExit("Couldn't load the new brain into Ollama. Your adapters are saved in data/training/adapters.")
    if (TRAINING / "adapters").exists():
        shutil.copytree(TRAINING / "adapters", TRAINING / f"adapters_v{version}", dirs_exist_ok=True)
    shutil.rmtree(fused, ignore_errors=True)

    say("5/6  Health check")
    problems = verify.check(name)

    say("6/6  Switching")
    smaller = SIZES_B.get(chosen["ollama"], 8) < SIZES_B.get(brain.base_model(), 8)
    hist = state().get("mirror_history", [])
    hist.append({"model": name, "date": time.strftime("%Y-%m-%d %H:%M"), "examples": stats["train"],
                 "twin": stats["twin"], "healthy": not problems, "base": chosen["hf"], "backend": chosen["backend"]})
    upd = {"mirror_version": version, "mirror_history": hist}
    if problems:
        print("  ! The new brain has problems: " + "; ".join(problems))
        print(f"  EIDOL keeps its current brain. You can still try {name} from the Mirror tab.")
    elif smaller:
        # a smaller brain knows you better but is less capable: use it for the twin, keep the big one for tasks
        upd.update(mirror_model=name, use_mirror=False, twin_model=name, mirror_has_twin=stats["twin"] > 0)
        print(f"  ✓ {name} is healthy. It's smaller than your main brain ({brain.base_model()}), so EIDOL uses it")
        print("    for your Twin (writing like you) and keeps the bigger brain for tasks.")
        print("    Want it for everything? Mirror tab -> Brain -> use.")
    else:
        upd.update(mirror_model=name, use_mirror=True, twin_model=name, mirror_has_twin=stats["twin"] > 0)
        print(f"  ✓ {name} is healthy and is now EIDOL's brain.")
    update_state(**upd)
    print(f"\nDone in {int((time.time() - t0) // 60)} min. No restart needed.")


if __name__ == "__main__":
    os.chdir(ROOT)
    main()
