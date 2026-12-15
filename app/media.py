"""ffmpeg / ffprobe wrappers."""
import json
import os
import re
import subprocess
import threading

from . import paths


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


def build_style(style: dict) -> str:
    parts = [
        f"FontName={style.get('font') or 'Microsoft YaHei'}",
        f"FontSize={int(style.get('size') or 22)}",
        f"PrimaryColour={_ass_color(style.get('color') or '#FFFFFF')}",
        f"OutlineColour={_ass_color(style.get('outline_color') or '#000000')}",
        f"BorderStyle=1",
        f"Outline={float(style.get('outline') or 0)}",
        f"Shadow={float(style.get('shadow') or 0)}",
        f"Alignment={int(style.get('alignment') or 2)}",
        f"MarginV={int(style.get('margin_v') or 36)}",
        f"Bold={-1 if style.get('bold') else 0}",
    ]
    return ",".join(parts)


def burn(video: str, srt_path: str, out_path: str, style: dict, duration: float,
         progress=None, cancel: threading.Event | None = None, soft: bool = False) -> str:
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
    style_str = build_style(style).replace("'", "")
    vf = f"subtitles={rel}:force_style='{style_str}'"
    cmd = [
        paths.ffmpeg_path(), "-v", "error", "-y", "-i", video,
        "-vf", vf,
        "-c:v", "libx264", "-preset", str(style.get("preset") or "veryfast"),
        "-crf", str(style.get("crf") or 20),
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
    if proc.returncode != 0:
        err = (proc.stderr.read() or b"").decode("utf-8", "replace") if proc.stderr else ""
        raise RuntimeError(err[:2000] or "ffmpeg 合成失败")
    if progress:
        progress(1.0)
    return out_path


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
        raise RuntimeError((err or b"").decode("utf-8", "replace")[:2000] or "无法读取音频波形")
    if not chunks:
        return b""
    vals = np.concatenate(chunks)
    peak = float(np.percentile(vals, 99.5)) if vals.size else 0.0
    if peak <= 1e-6:
        return bytes(vals.size)
    norm = np.clip(vals / peak, 0.0, 1.0)
    # sqrt keeps quiet speech visible without making silence look loud
    return (np.sqrt(norm) * 255.0).astype(np.uint8).tobytes()
