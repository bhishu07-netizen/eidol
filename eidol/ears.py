"""EIDOL's ears: Whisper speech-to-text, running locally (faster-whisper). Audio never leaves your home computer."""
import io
import os
import threading

_model = None
_lock = threading.Lock()
_error = None


def available() -> bool:
    import importlib.util
    return importlib.util.find_spec("faster_whisper") is not None


def status() -> str:
    if _model is not None:
        return "ready"
    if _error:
        return "error: " + _error
    return "loading" if available() else "not installed"


def load():
    global _model, _error
    with _lock:
        if _model is not None:
            return _model
        try:
            from faster_whisper import WhisperModel
            name = os.getenv("WHISPER_MODEL") or "small.en"
            _model = None
            try:   # NVIDIA GPU only when there's room for it next to the brain (see use_gpu())
                import ctranslate2
                import numpy as np
                if use_gpu() and ctranslate2.get_cuda_device_count() > 0:
                    m = WhisperModel(name, device="cuda", compute_type="int8_float16")
                    list(m.transcribe(np.zeros(16000, dtype=np.float32))[0])   # proves the GPU path really works
                    _model = m
            except Exception:  # noqa: BLE001
                _model = None
            if _model is None:
                _model = WhisperModel(name, device="cpu", compute_type="int8")
            _error = None
        except Exception as e:  # noqa: BLE001
            _error = str(e)[:200]
            raise
    return _model


def use_gpu() -> bool:
    """WHISPER_DEVICE = auto | cpu | cuda. 'auto' (default) uses the GPU only if it has 6 GB or more.
    On a 4 GB GPU (RTX 3050 laptop) Whisper on the GPU takes about 1 GB, which pushes part of the brain
    onto the CPU and makes every reply many times slower. On the CPU, Whisper small.en still transcribes
    a short sentence in about a second."""
    want = (os.getenv("WHISPER_DEVICE") or "auto").strip().lower()
    if want in ("cpu", "cuda"):
        return want == "cuda"
    try:
        from .hardware import _gpu
        return _gpu()[1] >= 6
    except Exception:  # noqa: BLE001
        return False


def device() -> str:
    m = _model
    if m is None:
        return ""
    try:
        return "gpu" if str(getattr(m.model, "device", "cpu")) == "cuda" else "cpu"
    except Exception:  # noqa: BLE001
        return ""


def preload():
    if available():
        threading.Thread(target=lambda: _safe_load(), daemon=True).start()


def _safe_load():
    try:
        load()
    except Exception:  # noqa: BLE001
        pass


HALLUCINATIONS = {"thank you.", "thanks for watching!", "thank you for watching.", "you", ".", "bye.", "okay."}


def wav_to_array(wav: bytes):
    """16 kHz mono 16-bit WAV (what the HUD sends) -> float32 numpy array."""
    import wave

    import numpy as np
    with wave.open(io.BytesIO(wav)) as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError("expected 16-bit mono wav")
        rate, frames = w.getframerate(), w.readframes(w.getnframes())
    audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if rate != 16000:
        idx = np.linspace(0, len(audio) - 1, int(len(audio) * 16000 / rate))
        audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
    return audio


def transcribe(wav: bytes) -> str:
    model = load()
    audio = wav_to_array(wav)
    from .config import name as _name
    name = _name()
    lang = os.getenv("WHISPER_LANG", "en") or None
    with _lock:
        segments, _ = model.transcribe(
            audio, language=lang, beam_size=1, condition_on_previous_text=False,
            initial_prompt=f"Hey {name}. {name}, open Chrome.",
        )
        parts = [s.text.strip() for s in segments if s.no_speech_prob < 0.6]
    text = " ".join(parts).strip()
    return "" if text.lower() in HALLUCINATIONS else text
