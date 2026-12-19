"""EIDOL's picture maker. Runs on a second computer (ideally one with an NVIDIA GPU), not on EIDOL's own laptop.

Your main EIDOL calls it over your home Wi-Fi with a secret key, the same way your iPad does.
Nothing goes to the internet: the model runs here, and the prompt never leaves your network.

  python image_server.py            # real pictures (needs the GPU setup in README-image.md)
  IMAGE_FAKE=true python image_server.py   # test mode: draws a plain card, no GPU needed
"""
import io
import os
import secrets
import threading
from pathlib import Path

from flask import Flask, Response, abort, request

HERE = Path(__file__).resolve().parent
KEY_FILE = HERE / "key.txt"
PORT = int(os.getenv("IMAGE_PORT", "7790"))
# Quality mode (default): SDXL base 1.0, 1024 px, 30 steps. Slow (1-3 min on a 4 GB GPU) but detailed.
# Fast mode (IMAGE_QUALITY=fast): SD-Turbo, 512 px, 4 steps. Seconds, but rougher.
# best (default): FLUX.1 schnell, compressed (GGUF) to fit a 4 GB GPU. Best detail; falls back to high if it fails.
# high: SDXL base 1.0, 1024 px, 30 steps.   fast: SD-Turbo, 512 px, 4 steps.
QUALITY = os.getenv("IMAGE_QUALITY", "best").lower()
FLUX_REPO = "black-forest-labs/FLUX.1-schnell"
FLUX_GGUF = os.getenv("IMAGE_FLUX_GGUF", "https://huggingface.co/city96/FLUX.1-schnell-gguf/blob/main/flux1-schnell-Q4_K_S.gguf")
SIZE = int(os.getenv("IMAGE_SIZE", "1024"))
if QUALITY == "fast":
    MODEL = os.getenv("IMAGE_MODEL", "stabilityai/sd-turbo")
    SIZE, STEPS, CFG = 512, 4, 0.0
elif QUALITY == "high":
    MODEL = os.getenv("IMAGE_MODEL", "stabilityai/stable-diffusion-xl-base-1.0")
    STEPS, CFG = int(os.getenv("IMAGE_STEPS", "30")), 6.5
else:
    MODEL = FLUX_REPO
    STEPS, CFG = 4, 0.0
NEGATIVE = "blurry, low quality, deformed, extra fingers, watermark, signature, text, jpeg artifacts"
FAKE = os.getenv("IMAGE_FAKE", "false").lower() in ("1", "true", "yes")
LAN = os.getenv("IMAGE_LAN", "true").lower() in ("1", "true", "yes")
MAX_PROMPT = 500

app = Flask(__name__)
_lock = threading.Lock()            # one picture at a time: the GPU can't do two at once
_pipes = {}


def _key() -> str:
    k = os.getenv("IMAGE_KEY", "").strip()
    if k:
        return k
    if not KEY_FILE.exists():
        KEY_FILE.write_text(secrets.token_urlsafe(24), encoding="utf-8")
        print(f"  Created {KEY_FILE.name}. Copy its text into IMAGE_KEY in EIDOL's .env on your main laptop.")
    return KEY_FILE.read_text(encoding="utf-8").strip()


def _load_flux():
    if "flux" not in _pipes:
        import torch
        from diffusers import FluxPipeline, FluxTransformer2DModel, GGUFQuantizationConfig
        print("  Loading FLUX.1 schnell (first time downloads several GB)...")
        tr = FluxTransformer2DModel.from_single_file(
            FLUX_GGUF, quantization_config=GGUFQuantizationConfig(compute_dtype=torch.bfloat16),
            torch_dtype=torch.bfloat16)
        p = FluxPipeline.from_pretrained(FLUX_REPO, transformer=tr, torch_dtype=torch.bfloat16)
        p.enable_model_cpu_offload()     # only the part in use sits on the 4 GB GPU
        _pipes["flux"] = p
    return _pipes["flux"]


def _load_sdxl(model: str):
    if model not in _pipes:
        import torch
        from diffusers import AutoPipelineForText2Image
        print(f"  Loading {model} (first time downloads it, several GB)...")
        p = AutoPipelineForText2Image.from_pretrained(model, torch_dtype=torch.float16, variant="fp16",
                                                      use_safetensors=True, low_cpu_mem_usage=True)
        p.enable_attention_slicing()
        p.enable_vae_tiling()
        p.enable_model_cpu_offload()
        _pipes[model] = p
    return _pipes[model]


def _run_flux(prompt: str):
    return _load_flux()(prompt=prompt, num_inference_steps=STEPS, guidance_scale=0.0,
                        height=SIZE, width=SIZE, max_sequence_length=256).images[0]


def _run_sdxl(prompt: str, model: str, size: int):
    return _load_sdxl(model)(prompt=prompt, negative_prompt=NEGATIVE, num_inference_steps=STEPS,
                             guidance_scale=CFG, width=size, height=size).images[0]


def _draw(prompt: str) -> bytes:
    from PIL import Image, ImageDraw
    if FAKE:
        img = Image.new("RGB", (512, 512), (24, 22, 20))
        d = ImageDraw.Draw(img)
        d.text((24, 24), "TEST PICTURE (fake mode)", fill=(242, 181, 107))
        for i, line in enumerate([prompt[i:i + 56] for i in range(0, len(prompt), 56)][:8]):
            d.text((24, 70 + i * 22), line, fill=(235, 229, 217))
    elif QUALITY == "best":
        try:
            img = _run_flux(prompt)
        except Exception as e:  # noqa: BLE001
            print(f"  FLUX failed ({str(e)[:160]}). Falling back to SDXL.")
            img = _run_sdxl(prompt, "stabilityai/stable-diffusion-xl-base-1.0", 1024)
    elif QUALITY == "high":
        img = _run_sdxl(prompt, MODEL, SIZE)
    else:
        img = _run_sdxl(prompt, MODEL, 512)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@app.post("/generate")
def generate():
    if request.headers.get("X-EIDOL-Key", "") != _key():
        abort(401)
    prompt = str((request.json or {}).get("prompt", "")).strip()
    if not prompt or len(prompt) > MAX_PROMPT:
        return {"error": f"Give a prompt of 1 to {MAX_PROMPT} characters."}, 400
    if not _lock.acquire(blocking=False):
        return {"error": "Already drawing something. Try again in a moment."}, 429
    try:
        png = _draw(prompt)
    except Exception as e:  # noqa: BLE001
        return {"error": f"Couldn't draw: {str(e)[:200]}"}, 500
    finally:
        _lock.release()
    return Response(png, mimetype="image/png")


@app.get("/health")
def health():
    return {"ok": True, "model": "fake" if FAKE else MODEL, "quality": QUALITY, "steps": STEPS}


if __name__ == "__main__":
    host = "0.0.0.0" if LAN else "127.0.0.1"   # 0.0.0.0 = reachable from your Wi-Fi, still key-protected
    _key()
    print(f"  Picture server on http://{host}:{PORT}  ({'fake test mode' if FAKE else f'{QUALITY}: {MODEL}'})")
    app.run(host=host, port=PORT, threaded=False)
