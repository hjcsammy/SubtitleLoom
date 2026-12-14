"""faster-whisper wrapper: cached models, streaming segments, clip re-recognition."""
import os
import re
import threading

from . import glossary, paths

_MODELS = {}
_LOCK = threading.Lock()

CJK = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]")


def _mostly_cjk(text: str) -> bool:
    if not text:
        return False
    return len(CJK.findall(text)) / max(1, len(text)) > 0.3


def normalize_text(text: str) -> str:
    """Whisper tends to insert spaces in CJK and ASCII punctuation."""
    t = (text or "").strip()
    if not t:
        return t
    if _mostly_cjk(t):
        t = re.sub(r"\s+", "", t)
        out = []
        for i, ch in enumerate(t):
            prev = t[i - 1] if i > 0 else ""
            nxt = t[i + 1] if i + 1 < len(t) else ""
            if ch == "," and not (prev.isdigit() and nxt.isdigit()):
                ch = "，"
            elif ch == "." and not (prev.isdigit() and nxt.isdigit()):
                ch = "。"
            elif ch == "?":
                ch = "？"
            elif ch == "!":
                ch = "！"
            elif ch == ":" and not (prev.isdigit() and nxt.isdigit()):
                ch = "："
            elif ch == ";":
                ch = "；"
            out.append(ch)
        t = "".join(out)
    else:
        t = re.sub(r"\s{2,}", " ", t).strip()
    return t


def cuda_available() -> bool:
    """Cheap check that avoids importing ctranslate2 (which can stall under WebView2)."""
    try:
        if os.name == "nt":
            sys32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
            return os.path.isfile(os.path.join(sys32, "nvcuda.dll"))
        return os.path.exists("/dev/nvidia0")
    except Exception:
        return False


def load_model(model_id: str, compute_type: str = "int8", cpu_threads: int = 0, device: str = "auto"):
    from faster_whisper import WhisperModel

    path = os.path.join(paths.MODELS_DIR, model_id)
    if not os.path.isfile(os.path.join(path, "model.bin")):
        raise RuntimeError(f"模型未安装: {model_id}")
    if not cpu_threads or cpu_threads <= 0:
        cpu_threads = max(4, min(16, (os.cpu_count() or 8)))

    dev = device
    if dev == "auto":
        dev = "cuda" if cuda_available() else "cpu"
    ctype = compute_type
    if dev == "cuda":
        ctype = "float16"
    elif ctype in ("float16", "int8_float16"):
        ctype = "int8"

    key = (path, dev, ctype, cpu_threads)
    with _LOCK:
        if key in _MODELS:
            return _MODELS[key]
    try:
        m = WhisperModel(path, device=dev, compute_type=ctype, cpu_threads=cpu_threads)
    except Exception:
        if dev == "cuda":
            m = WhisperModel(path, device="cpu", compute_type="int8", cpu_threads=cpu_threads)
            dev, ctype = "cpu", "int8"
        else:
            raise
    with _LOCK:
        _MODELS[key] = m
    return m


def transcribe(audio_path: str, opts: dict, on_segment=None, cancel: threading.Event | None = None) -> dict:
    """Run transcription; call on_segment(cue) for each accepted segment."""
    model_id = opts.get("model") or "large-v3"
    model = load_model(
        model_id,
        compute_type=opts.get("compute_type") or "int8",
        cpu_threads=int(opts.get("cpu_threads") or 0),
        device=opts.get("device") or "auto",
    )
    language = opts.get("language") or "auto"
    kwargs = dict(
        task=opts.get("task") or "transcribe",
        beam_size=int(opts.get("beam_size") or 5),
        vad_filter=bool(opts.get("vad", True)),
        condition_on_previous_text=bool(opts.get("condition_on_previous_text", True)),
        temperature=[0.0, 0.2, 0.4, 0.6],
        no_speech_threshold=0.6,
        log_prob_threshold=-1.0,
        compression_ratio_threshold=2.4,
    )
    if language and language != "auto":
        kwargs["language"] = language
    prompt = (opts.get("initial_prompt") or "").strip()
    if prompt:
        kwargs["initial_prompt"] = prompt

    segments, info = model.transcribe(audio_path, **kwargs)
    fixes = glossary.rules()
    cues = []
    for seg in segments:
        if cancel is not None and cancel.is_set():
            break
        text = glossary.apply(normalize_text(seg.text), fixes)
        if not text:
            continue
        cue = {
            "start": round(float(seg.start), 3),
            "end": round(float(seg.end), 3),
            "text": text,
            "conf": round(float(seg.avg_logprob), 3),
            "nsp": round(float(seg.no_speech_prob), 3),
        }
        cues.append(cue)
        if on_segment:
            on_segment(cue)
    return {
        "cues": cues,
        "language": getattr(info, "language", None),
        "language_probability": round(float(getattr(info, "language_probability", 0.0) or 0.0), 3),
        "duration": round(float(getattr(info, "duration", 0.0) or 0.0), 3),
    }
