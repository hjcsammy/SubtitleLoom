"""ffmpeg / ffprobe wrappers."""
import json
import os
import re
import subprocess
import threading

from . import paths
from .i18n import tr


def _run(cmd, timeout=120):
    p = subprocess.run(cmd, capture_output=True, timeout=timeout,
                       creationflags=0x08000000 if os.name == "nt" else 0)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or b"").decode("utf-8", "replace")[:2000])
    return p.stdout.decode("utf-8", "replace")


def probe(path: str) -> dict:
    out = _run([
        paths.ffprobe_path(), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", path,
    ])
    data = json.loads(out)
    fmt = data.get("format", {})
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    audio = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    duration = float(fmt.get("duration") or (video or {}).get("duration") or 0)
    fps = 0.0
    if video and video.get("r_frame_rate"):
        try:
            a, b = video["r_frame_rate"].split("/")
            fps = float(a) / float(b or 1)
        except Exception:
            fps = 0.0
    return {
        "path": os.path.abspath(path),
        "duration": round(duration, 3),
        "size": int(fmt.get("size") or 0),
        "format": fmt.get("format_name", ""),
        "has_video": bool(video),
        "has_audio": bool(audio),
        "width": (video or {}).get("width", 0),
        "height": (video or {}).get("height", 0),
        "fps": round(fps, 3),
        "vcodec": (video or {}).get("codec_name", ""),
        "acodec": (audio or {}).get("codec_name", ""),
        "sample_rate": int((audio or {}).get("sample_rate") or 0),
        "channels": int((audio or {}).get("channels") or 0),
    }


def extract_wav(video: str, out_wav: str, start: float | None = None, end: float | None = None,
                sample_rate: int = 16000) -> str:
    cmd = [paths.ffmpeg_path(), "-v", "error", "-y"]
    if start is not None:
        cmd += ["-ss", f"{max(0.0, start):.3f}"]
    cmd += ["-i", video]
    if end is not None:
        if start is None:
            cmd += ["-to", f"{max(0.0, end):.3f}"]
        else:
            # -ss 放在 -i 前面是"输入定位"，输出时间戳会从 0 重新计时，
            # 此时 -to 是按输出时间算的：写 -to 136 会从第 128 秒一直录到第 264 秒。
            # 要截 start~end 这一段，必须给时长 -t。
            cmd += ["-t", f"{max(0.05, end - start):.3f}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le", out_wav]
    _run(cmd, timeout=600)
    return out_wav


def thumbnail(video: str, t: float, out_jpg: str, width: int = 240) -> str:
    cmd = [
        paths.ffmpeg_path(), "-v", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", video,
        "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "4", out_jpg,
    ]
    _run(cmd, timeout=60)
    return out_jpg


def _ass_color(hex_color: str, alpha: str = "00") -> str:
    h = (hex_color or "#FFFFFF").lstrip("#")
    if len(h) != 6:
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha}{b}{g}{r}".upper()


# The preview draws styles against a 720p stage.  FFmpeg's SRT->ASS bridge
# lays the text out on a 384x288 script, so scale before handing values to libass.
STYLE_REFERENCE_HEIGHT = 720.0
SRT_SCRIPT_HEIGHT = 288.0
STYLE_SRT_SCALE = SRT_SCRIPT_HEIGHT / STYLE_REFERENCE_HEIGHT


def build_style(style: dict, scale: float = 1.0) -> str:
    size = float(style.get("size") or 22) * scale
    outline = float(style.get("outline") or 0) * scale
    shadow = float(style.get("shadow") or 0) * scale
    margin_v = float(style.get("margin_v") or 36) * scale
    parts = [
        f"FontName={style.get('font') or 'Microsoft YaHei'}",
        f"FontSize={size:.3f}",
        f"PrimaryColour={_ass_color(style.get('color') or '#FFFFFF')}",
        f"OutlineColour={_ass_color(style.get('outline_color') or '#000000')}",
        f"BorderStyle=1",
        f"Outline={outline:.3f}",
        f"Shadow={shadow:.3f}",
        f"Alignment={int(style.get('alignment') or 2)}",
        f"MarginV={margin_v:.3f}",
        f"Bold={-1 if style.get('bold') else 0}",
    ]
    return ",".join(parts)


H264_ENCODERS = ("h264_nvenc", "h264_qsv", "h264_amf", "libx264")
_ENCODER_NAMES = None
_ENCODER_ALIASES = {"nvenc": "h264_nvenc", "qsv": "h264_qsv", "amf": "h264_amf", "x264": "libx264"}
_ENCODER_OK = {}


def h264_encoders() -> list:
    """Return the H.264 encoders compiled into the bundled ffmpeg."""
    global _ENCODER_NAMES
    if _ENCODER_NAMES is None:
        found = []
        try:
            out = _run([paths.ffmpeg_path(), "-hide_banner", "-encoders"], timeout=20)
            for line in out.splitlines():
                m = re.match(r"^\s*V\S*\s+(\S+)", line)
                if m and m.group(1) in H264_ENCODERS:
                    found.append(m.group(1))
        except Exception:
            found = []
        _ENCODER_NAMES = found or ["libx264"]
    return list(_ENCODER_NAMES)


def encoder_usable(encoder: str) -> bool:
    """Probe a hardware encoder once with a tiny synthetic frame."""
    if encoder == "libx264":
        return "libx264" in h264_encoders()
    if encoder not in h264_encoders():
        return False
    if encoder not in _ENCODER_OK:
        cmd = [
            paths.ffmpeg_path(), "-hide_banner", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=128x72:rate=10:duration=0.2",
            "-frames:v", "2",
        ] + _burn_video_args(encoder, {"preset": "veryfast", "crf": 23}) + ["-f", "null", "-"]
        try:
            p = subprocess.run(cmd, capture_output=True, timeout=15,
                               creationflags=0x08000000 if os.name == "nt" else 0)
            _ENCODER_OK[encoder] = p.returncode == 0
        except Exception:
            _ENCODER_OK[encoder] = False
    return _ENCODER_OK[encoder]


def usable_h264_encoders() -> list:
    return [e for e in H264_ENCODERS if encoder_usable(e)]


def encoder_order(requested: str, available=None) -> list:
    """Resolve auto/hardware/CPU to a fallback order, always ending in libx264."""
    avail = set(usable_h264_encoders() if available is None else available)
    req = (requested or "auto").strip().lower()
    req = _ENCODER_ALIASES.get(req, req)
    if req == "cpu":
        req = "libx264"
    if req == "libx264":
        return ["libx264"] if "libx264" in avail else []
    if req in avail:
        return [e for e in (req, "libx264") if e in avail]
    order = [e for e in ("h264_nvenc", "h264_qsv", "h264_amf") if e in avail]
    if "libx264" in avail:
        order.append("libx264")
    return order


def _burn_video_args(encoder: str, style: dict) -> list:
    preset = str(style.get("preset") or "veryfast").lower()
    crf = str(style.get("crf") if style.get("crf") is not None else 20)
    if encoder == "libx264":
        return ["-c:v", "libx264", "-preset", preset, "-crf", crf]
    if encoder == "h264_nvenc":
        p = {"ultrafast": "p1", "veryfast": "p2", "faster": "p3", "fast": "p3",
             "medium": "p4", "slow": "p6"}.get(preset, "p4")
        return ["-c:v", "h264_nvenc", "-preset", p, "-rc", "vbr", "-cq", crf,
                "-b:v", "0", "-pix_fmt", "yuv420p"]
    if encoder == "h264_qsv":
        p = {"ultrafast": "veryfast", "veryfast": "veryfast", "faster": "faster",
             "fast": "fast", "medium": "medium", "slow": "slow"}.get(preset, "medium")
        return ["-c:v", "h264_qsv", "-preset", p, "-global_quality", crf, "-pix_fmt", "nv12"]
    if encoder == "h264_amf":
        q = {"ultrafast": "speed", "veryfast": "speed", "faster": "balanced",
             "medium": "balanced", "slow": "quality"}.get(preset, "balanced")
        return ["-c:v", "h264_amf", "-quality", q, "-rc", "cqp",
                "-qp_i", crf, "-qp_p", crf, "-qp_b", crf]
    return ["-c:v", "libx264", "-preset", preset, "-crf", crf]


def burn(video: str, srt_path: str, out_path: str, style: dict, duration: float,
         progress=None, cancel: threading.Event | None = None, soft: bool = False, log=None) -> str:
    if soft:
        cmd = [
            paths.ffmpeg_path(), "-v", "error", "-y", "-i", video, "-i", srt_path,
            "-map", "0:v", "-map", "0:a?", "-map", "1:s",
            "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text",
            "-metadata:s:s:0", "language=chi", out_path,
        ]
        _run(cmd, timeout=3600)
        if progress:
            progress(1.0)
        return out_path

    work = os.path.dirname(os.path.abspath(srt_path))
    rel = os.path.basename(srt_path)
    style_str = build_style(style, STYLE_SRT_SCALE).replace("'", "")
    vf = f"subtitles={rel}:force_style='{style_str}'"
    candidates = encoder_order(style.get("encoder") or "auto")
    if not candidates:
        raise RuntimeError(tr("ffmpeg 没有可用的 H.264 编码器",
                              "No usable H.264 encoder in ffmpeg"))
    errors = []
    for idx, encoder in enumerate(candidates):
        if log:
            if encoder == "libx264":
                log(tr("视频编码器：CPU (libx264)", "Video encoder: CPU (libx264)"))
            else:
                log(tr("视频编码器：{encoder}（硬件加速）",
                       "Video encoder: {encoder} (hardware acceleration)", encoder=encoder))
        cmd = [
            paths.ffmpeg_path(), "-v", "error", "-y", "-i", video,
            "-vf", vf,
        ] + _burn_video_args(encoder, style) + [
            "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart",
            "-progress", "pipe:1", "-nostats", out_path,
        ]
        proc = subprocess.Popen(cmd, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                creationflags=0x08000000 if os.name == "nt" else 0)
        last = 0.0
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                if cancel is not None and cancel.is_set():
                    proc.kill()
                    raise RuntimeError("cancelled")
                line = raw.decode("utf-8", "replace").strip()
                m = re.match(r"out_time_ms=(\d+)", line)
                if m and duration > 0:
                    cur = int(m.group(1)) / 1_000_000.0
                    if cur - last >= 0.4:
                        last = cur
                        if progress:
                            progress(min(0.999, cur / duration))
        finally:
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
                proc.wait(timeout=5)
        if proc.returncode == 0:
            if progress:
                progress(1.0)
            return out_path
        err = (proc.stderr.read() or b"").decode("utf-8", "replace") if proc.stderr else ""
        errors.append(f"{encoder}: {err[:800] or tr('ffmpeg 合成失败', 'ffmpeg compose failed')}")
        if cancel is not None and cancel.is_set():
            raise RuntimeError("cancelled")
        try:
            if os.path.isfile(out_path):
                os.remove(out_path)
        except Exception:
            pass
        if idx + 1 < len(candidates) and log:
            log(tr("{encoder} 不可用，改用 {next}", "{encoder} unavailable; switching to {next}",
                   encoder=encoder, next=candidates[idx + 1]))
    raise RuntimeError("\n".join(errors)[-2000:] or tr("ffmpeg 合成失败", "ffmpeg compose failed"))


def concat_clip(video: str, out_path: str, start: float, end: float) -> str:
    """Cut a clip (used for the in-app segment preview when needed)."""
    cmd = [
        paths.ffmpeg_path(), "-v", "error", "-y", "-ss", f"{max(0.0, start):.3f}",
        "-to", f"{max(0.0, end):.3f}", "-i", video,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-c:a", "aac", out_path,
    ]
    _run(cmd, timeout=1200)
    return out_path


def waveform(path: str, rate: int = 100) -> bytes:
    """Return an RMS audio envelope as one byte (0-255) per 1/rate second.

    The audio is decoded at 8 kHz mono; the result is stored in a compact byte string
    that the UI draws directly and zooms/pans without another ffmpeg pass.
    """
    import numpy as np

    rate = max(20, min(200, int(rate)))
    sample_rate = 8000
    bucket = max(1, sample_rate // rate)
    cmd = [
        paths.ffmpeg_path(), "-v", "error", "-i", path,
        "-vn", "-ac", "1", "-ar", str(sample_rate), "-f", "s16le", "-",
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            creationflags=0x08000000 if os.name == "nt" else 0)
    chunks = []
    carry = np.empty(0, dtype=np.float32)
    odd = b""
    try:
        assert proc.stdout is not None
        while True:
            raw = proc.stdout.read(1 << 20)
            if not raw:
                break
            if odd:
                raw = odd + raw
                odd = b""
            if len(raw) % 2:
                odd = raw[-1:]
                raw = raw[:-1]
            if not raw:
                continue
            samples = np.frombuffer(raw, dtype="<i2").astype(np.float32)
            if carry.size:
                samples = np.concatenate([carry, samples])
            n = samples.size // bucket
            if n:
                blocks = samples[: n * bucket].reshape(n, bucket)
                chunks.append(np.sqrt(np.mean(blocks * blocks, axis=1)))
                samples = samples[n * bucket:]
            carry = samples
        err = proc.stderr.read() if proc.stderr else b""
        code = proc.wait()
    except BaseException:
        proc.kill()
        raise
    if code != 0:
        raise RuntimeError((err or b"").decode("utf-8", "replace")[:2000]
                           or tr("无法读取音频波形", "Unable to read the audio waveform"))
    if not chunks:
        return b""
    vals = np.concatenate(chunks)
    peak = float(np.percentile(vals, 99.5)) if vals.size else 0.0
    if peak <= 1e-6:
        return bytes(vals.size)
    norm = np.clip(vals / peak, 0.0, 1.0)
    # sqrt keeps quiet speech visible without making silence look loud
    return (np.sqrt(norm) * 255.0).astype(np.uint8).tobytes()
