"""faster-whisper wrapper: cached models, streaming segments, clip re-recognition."""
import os
import re
import threading

from . import glossary, gpu, paths
from .i18n import tr

_MODELS = {}
_MODEL_INFO = {}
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


def _load_model_with_info(model_id: str, compute_type: str = "int8", cpu_threads: int = 0, device: str = "auto"):
    gpu.activate()
    from faster_whisper import WhisperModel

    path = os.path.join(paths.MODELS_DIR, model_id)
    if not os.path.isfile(os.path.join(path, "model.bin")):
        raise RuntimeError(tr("模型未安装: {mid}", "Model not installed: {mid}", mid=model_id))
    if not cpu_threads or cpu_threads <= 0:
        cpu_threads = max(4, min(16, (os.cpu_count() or 8)))

    requested = device or "auto"
    status = gpu.status()
    fallback = ""
    if requested == "cpu":
        dev = "cpu"
    elif not status["driver"]:
        dev = "cpu"
        if requested == "cuda":
            fallback = tr("未检测到 NVIDIA 显卡驱动", "No NVIDIA GPU driver detected")
    elif not status["ready"]:
        dev = "cpu"
        if status["missing"]:
            fallback = tr("缺少 CUDA 运行库：", "Missing CUDA runtime: ") + " / ".join(status["missing"])
        else:
            fallback = tr("未检测到可用的 CUDA 运行库", "No usable CUDA runtime detected")
    else:
        dev = "cuda"
    ctype = compute_type
    if dev == "cuda":
        # int8_float32 works on Pascal (GTX 10xx) as well as newer GPUs;
        # float16 is refused there by CTranslate2.
        if not ctype or ctype == "int8":
            ctype = "int8_float32"
    elif ctype in ("float16", "int8_float16"):
        ctype = "int8"

    key = (path, dev, ctype, cpu_threads)
    with _LOCK:
        if key in _MODELS:
            return _MODELS[key], dict(_MODEL_INFO.get(key) or {})
    try:
        m = WhisperModel(path, device=dev, compute_type=ctype, cpu_threads=cpu_threads)
    except Exception as e:
        if dev == "cuda":
            reason = tr("CUDA 初始化失败：{type}: {err}", "CUDA initialization failed: {type}: {err}",
                        type=type(e).__name__, err=e)
            fallback = (fallback + tr("；", "; ") + reason) if fallback else reason
            m = WhisperModel(path, device="cpu", compute_type="int8", cpu_threads=cpu_threads)
            dev, ctype = "cpu", "int8"
        else:
            raise
    key = (path, dev, ctype, cpu_threads)
    info = {
        "device": dev,
        "compute_type": ctype,
        "requested_device": requested,
        "fallback": fallback[:500],
    }
    with _LOCK:
        if key not in _MODELS:
            _MODELS[key] = m
            _MODEL_INFO[key] = info
        else:
            m = _MODELS[key]
            info = dict(_MODEL_INFO.get(key) or info)
    return m, info


def load_model(model_id: str, compute_type: str = "int8", cpu_threads: int = 0, device: str = "auto"):
    return _load_model_with_info(model_id, compute_type, cpu_threads, device)[0]


def transcribe(audio_path: str, opts: dict, on_segment=None, cancel: threading.Event | None = None) -> dict:
    """Run transcription; call on_segment(cue) for each accepted segment."""
    model_id = opts.get("model") or "large-v3"
    model, model_info = _load_model_with_info(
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
        "device": model_info.get("device", "cpu"),
        "compute_type": model_info.get("compute_type", ""),
        "requested_device": model_info.get("requested_device", opts.get("device") or "auto"),
        "fallback": model_info.get("fallback", ""),
    }
