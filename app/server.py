"""Local HTTP API for the SubtitleLoom UI."""
import base64
import hashlib
import json
import os
import queue
import shutil
import subprocess
import threading
import time
import uuid

from flask import Flask, Response, abort, jsonify, request, send_file, stream_with_context

from . import ai as ai_mod
from . import asr, config, glossary, gpu, i18n, info as app_info, media, models_registry, paths, subtitles
from .i18n import tr

app = Flask(__name__, static_folder=paths.STATIC_DIR, static_url_path="/static")
app.config["JSON_AS_ASCII"] = False


@app.before_request
def _remember_ui_language():
    """Keep backend job/error messages in the language the UI is using."""
    lang = request.headers.get("X-UI-Lang") or request.args.get("lang")
    if lang:
        i18n.set_current(lang)

JOBS: dict = {}
JOBS_LOCK = threading.Lock()
THUMB_DIR = paths.ensure_dir(os.path.join(paths.TEMP_DIR, "thumbs"))
WAVE_DIR = paths.ensure_dir(os.path.join(paths.TEMP_DIR, "waveforms"))
_FFMPEG_LINE = None


class Job:
    def __init__(self, kind: str, meta: dict | None = None):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.meta = meta or {}
        self.cancel = threading.Event()
        self.q: queue.Queue = queue.Queue()
        self.created = time.time()
        self.finished = False

    def emit(self, ev: dict):
        if not self.finished:
            self.q.put(ev)

    def log(self, text: str, level: str = "info"):
        self.emit({"type": "log", "text": str(text), "level": level})

    def progress(self, value: float, text: str = ""):
        self.emit({"type": "progress", "value": max(0.0, min(1.0, float(value))), "text": text})

    def done(self, **data):
        self.emit({"type": "done", "data": data})
        self.finished = True
        self.q.put(None)

    def error(self, message: str):
        self.emit({"type": "error", "message": str(message)})
        self.finished = True
        self.q.put(None)


def _register(job: Job):
    with JOBS_LOCK:
        JOBS[job.id] = job
        # prune old jobs
        if len(JOBS) > 40:
            for k, j in sorted(JOBS.items(), key=lambda kv: kv[1].created)[:20]:
                if j.finished:
                    JOBS.pop(k, None)
    return job


def _start(target, *args, kind="task", meta=None):
    job = _register(Job(kind, meta))
    t = threading.Thread(target=target, args=(job, *args), daemon=True)
    t.start()
    return job


def _sse(job: Job):
    def gen():
        yield "event: open\ndata: {}\n\n"
        while True:
            try:
                ev = job.q.get(timeout=20)
            except queue.Empty:
                yield ": ping\n\n"
                continue
            if ev is None:
                break
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
    return Response(stream_with_context(gen()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------- state / config

@app.get("/api/health")
def health():
    return jsonify({"ok": True, "time": time.time(), "version": app_info.VERSION})


@app.get("/api/text")
def api_text():
    """UI string pack (RipPatch-style: backend ships the strings, frontend fills data-i18n slots)."""
    return jsonify(i18n.payload(request.args.get("lang")))


@app.get("/api/state")
def state():
    cfg = config.load()
    global _FFMPEG_LINE
    if _FFMPEG_LINE is None:
        try:
            p = subprocess.run([paths.ffmpeg_path(), "-version"], capture_output=True, timeout=15)
            _FFMPEG_LINE = (p.stdout or b"").decode("utf-8", "replace").splitlines()[0]
        except Exception as e:
            _FFMPEG_LINE = tr("ffmpeg 不可用: {err}", "ffmpeg unavailable: {err}", err=e)
    return jsonify({
        "ok": True,
        "config": cfg,
        "models": models_registry.catalog(),
        "ffmpeg": _FFMPEG_LINE,
        "cuda": asr.cuda_available(),
        "gpu": gpu.status(),
        "encoders": media.usable_h264_encoders(),
        "cpu_count": os.cpu_count(),
        "data_dir": paths.DATA_DIR,
        "models_dir": paths.MODELS_DIR,
        "frozen": paths.FROZEN,
        "app": app_info.as_dict(),
    })


@app.post("/api/config")
def save_config():
    cfg = config.save(request.get_json(force=True) or {})
    return jsonify({"ok": True, "config": cfg})


# ---------------------------------------------------------------- media

@app.post("/api/probe")
def probe():
    data = request.get_json(force=True) or {}
    path = data.get("path") or ""
    if not os.path.isfile(path):
        return jsonify({"ok": False, "error": tr(
            "文件不存在: {path}", "File not found: {path}", path=path,
        )}), 400
    try:
        info = media.probe(path)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    return jsonify({"ok": True, "info": info})


@app.get("/api/media")
def get_media():
    path = request.args.get("path", "")
    if not os.path.isfile(path):
        abort(404)
    return send_file(path, conditional=True)


@app.get("/api/thumb")
def thumb():
    path = request.args.get("path", "")
    t = float(request.args.get("t", "0"))
    w = int(request.args.get("w", "240"))
    if not os.path.isfile(path):
        abort(404)
    key = hashlib.md5(f"{path}|{t:.2f}|{w}".encode("utf-8")).hexdigest()
    out = os.path.join(THUMB_DIR, key + ".jpg")
    if not os.path.isfile(out):
        try:
            media.thumbnail(path, t, out, w)
        except Exception:
            abort(404)
    return send_file(out, mimetype="image/jpeg")


@app.get("/api/waveform")
def waveform():
    """Audio envelope for the timeline; cached per file size/mtime/rate."""
    path = request.args.get("path", "")
    try:
        rate = int(request.args.get("rate", "100"))
    except (TypeError, ValueError):
        rate = 100
    rate = max(20, min(200, rate))
    if not os.path.isfile(path):
        abort(404)
    try:
        st = os.stat(path)
        key = hashlib.md5(
            f"{os.path.abspath(path)}|{st.st_size}|{st.st_mtime_ns}|{rate}".encode("utf-8")
        ).hexdigest()
        cache = os.path.join(WAVE_DIR, key + ".bin")
        if os.path.isfile(cache):
            with open(cache, "rb") as f:
                peaks = f.read()
        else:
            peaks = media.waveform(path, rate)
            tmp = cache + f".{uuid.uuid4().hex[:6]}.tmp"
            with open(tmp, "wb") as f:
                f.write(peaks)
            os.replace(tmp, cache)
        return jsonify({
            "ok": True,
            "rate": rate,
            "peaks": base64.b64encode(peaks).decode("ascii"),
        })
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/api/frame-at")
def frame_at():
    """Return a single frame as jpeg (used by the 'cover/thumbnail' picker)."""
    data = request.get_json(force=True) or {}
    path = data.get("path", "")
    t = float(data.get("t") or 0)
    out = os.path.join(THUMB_DIR, f"f_{uuid.uuid4().hex[:8]}.jpg")
    media.thumbnail(path, t, out, int(data.get("w") or 640))
    return send_file(out, mimetype="image/jpeg")


# ---------------------------------------------------------------- dialogs

@app.post("/api/dialog")
def dialog():
    """Native file dialogs (fallback when the webview bridge is unavailable)."""
    data = request.get_json(force=True) or {}
    kind = data.get("kind") or "open"
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        if kind == "open":
            p = filedialog.askopenfilename(
                title=tr("选择视频文件", "Choose a video file"),
                filetypes=[(tr("视频文件", "Video files"), "*.mp4 *.mkv *.mov *.avi *.flv *.wmv *.ts *.m4v *.webm *.mp3 *.wav *.m4a"), (tr("所有文件", "All files"), "*.*")],
            )
        elif kind == "open_subs":
            p = filedialog.askopenfilename(
                title=tr("选择字幕文件", "Choose a subtitle file"),
                filetypes=[(tr("字幕文件", "Subtitle files"), "*.srt *.vtt *.ass *.ssa *.txt *.json"), (tr("所有文件", "All files"), "*.*")],
            )
        elif kind == "open_batch":
            batch = filedialog.askopenfilenames(
                title=tr("选择视频文件（可多选）", "Choose video files (multiple)"),
                filetypes=[(tr("视频文件", "Video files"), "*.mp4 *.mkv *.mov *.avi *.flv *.wmv *.ts *.m4v *.webm *.mp3 *.wav *.m4a"), (tr("所有文件", "All files"), "*.*")],
            )
            root.destroy()
            return jsonify({"ok": True, "paths": list(batch or [])})
        elif kind == "save":
            p = filedialog.asksaveasfilename(
                title=tr("保存文件", "Save file"),
                defaultextension=data.get("ext") or "",
                initialfile=data.get("name") or "",
                initialdir=data.get("dir") or "",
                filetypes=data.get("filetypes") or [(tr("所有文件", "All files"), "*.*")],
            )
        else:
            p = filedialog.askdirectory(title=tr("选择文件夹", "Choose a folder"), initialdir=data.get("dir") or "")
        root.destroy()
        return jsonify({"ok": True, "path": p or ""})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/api/reveal")
def reveal():
    data = request.get_json(force=True) or {}
    path = data.get("path") or ""
    if os.path.isdir(path):
        os.startfile(path)  # type: ignore[attr-defined]
    elif os.path.isfile(path):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    return jsonify({"ok": True})


# ---------------------------------------------------------------- transcribe jobs

def _opts_from(data: dict) -> dict:
    cfg = config.load()
    opts = {
        "model": data.get("model") or cfg.get("model") or "large-v3",
        "language": data.get("language") or cfg.get("language") or "zh",
        "compute_type": data.get("compute_type") or cfg.get("compute_type") or "int8",
        "device": data.get("device") or cfg.get("device") or "auto",
        "cpu_threads": data.get("cpu_threads") or cfg.get("cpu_threads") or 0,
        "beam_size": data.get("beam_size") or cfg.get("beam_size") or 5,
        "vad": data.get("vad", cfg.get("vad", True)),
        "condition_on_previous_text": data.get("condition_on_previous_text", cfg.get("condition_on_previous_text", True)),
        "initial_prompt": data.get("initial_prompt", cfg.get("initial_prompt", "")),
        "auto_split": data.get("auto_split", cfg.get("auto_split", True)),
        "auto_split_sec": data.get("auto_split_sec", cfg.get("auto_split_sec", 8.0)),
    }
    return opts


def _transcribe_worker(job: Job, video: str, opts: dict):
    wav = os.path.join(paths.TEMP_DIR, f"asr_{job.id}.wav")
    try:
        job.progress(0.01, tr("读取音轨…", "Reading audio…"))
        info = media.probe(video)
        duration = float(info.get("duration") or 0)
        if not info.get("has_audio"):
            raise RuntimeError(tr("该文件没有音频轨", "This file has no audio track"))
        media.extract_wav(video, wav)
        if job.cancel.is_set():
            raise RuntimeError("cancelled")
        job.progress(0.04, tr("加载模型…", "Loading model…"))
        count = [0]

        def on_segment(cue):
            count[0] += 1
            job.emit({"type": "segment", "cue": cue})
            if duration:
                job.progress(0.05 + 0.93 * min(1.0, cue["end"] / duration),
                             tr("已识别 {n} 句", "Recognized {n} cues", n=count[0]))

        job.log(tr("模型 {model}｜语言 {language}｜{dur}s 音频",
                   "Model {model} · language {language} · {dur}s audio",
                   model=opts["model"], language=opts["language"], dur=f"{duration:.1f}"))
        result = asr.transcribe(wav, opts, on_segment=on_segment, cancel=job.cancel)
        if job.cancel.is_set():
            raise RuntimeError("cancelled")
        job.log(tr("识别设备：{device} · {ctype}",
                   "Device: {device} · {ctype}",
                   device=str(result.get("device") or "cpu").upper(),
                   ctype=result.get("compute_type") or ""))
        if result.get("fallback"):
            job.log(tr("未使用 GPU：{fallback}", "GPU not used: {fallback}",
                       fallback=result["fallback"]))
        cues = result["cues"]
        if opts.get("auto_split", True):
            cues = subtitles.split_long(cues, float(opts.get("auto_split_sec") or 8.0), 26)
        job.progress(1.0, tr("识别完成", "Recognition complete"))
        job.done(
            cues=cues,
            language=result.get("language"),
            language_probability=result.get("language_probability"),
            duration=duration,
            media=info,
            device=result.get("device"),
            compute_type=result.get("compute_type"),
            requested_device=result.get("requested_device"),
            fallback=result.get("fallback"),
        )
    except Exception as e:
        job.error(tr("已取消", "Cancelled") if str(e) == "cancelled" else str(e))
    finally:
        try:
            if os.path.isfile(wav):
                os.remove(wav)
        except Exception:
            pass


@app.post("/api/jobs/transcribe")
def start_transcribe():
    data = request.get_json(force=True) or {}
    video = data.get("path") or ""
    if not os.path.isfile(video):
        return jsonify({"ok": False, "error": tr("视频不存在", "Video not found")}), 400
    mid = (data.get("model") or config.load().get("model") or "large-v3")
    if not models_registry.is_installed(mid):
        return jsonify({"ok": False, "error": tr(
            "模型 {mid} 未安装，请先在「模型」里下载",
            "Model {mid} is not installed. Download it under Models first.",
            mid=mid,
        )}), 400
    opts = _opts_from(data)
    job = _start(_transcribe_worker, video, opts, kind="transcribe")
    return jsonify({"ok": True, "job": job.id})


def _resume_worker(job: Job, video: str, opts: dict, start: float, end: float, prompt: str):
    wav = os.path.join(paths.TEMP_DIR, f"resume_{job.id}.wav")
    try:
        s = max(0.0, float(start or 0))
        e = float(end or 0)
        if e <= 0:
            e = float(media.probe(video).get("duration") or 0)
        if e <= s + 0.05:
            job.done(cues=[], text="", start=s, end=e)
            return
        job.progress(0.01, tr("读取剩余音频…", "Reading remaining audio…"))
        media.extract_wav(video, wav, start=s, end=e)
        if job.cancel.is_set():
            raise RuntimeError("cancelled")
        o = dict(opts)
        base = (o.get("initial_prompt") or "").strip()
        if prompt:
            o["initial_prompt"] = ((base + " " + prompt).strip() if base else prompt)[-600:]
        o["condition_on_previous_text"] = False
        span = max(0.01, e - s)

        def on_segment(cue):
            if span > 0:
                job.progress(0.05 + 0.92 * min(1.0, max(0.0, float(cue.get("end") or 0)) / span),
                             tr("继续识别…", "Resuming recognition…"))

        job.log(tr("从 {start}s 继续识别，剩余 {span}s 音频",
                   "Resuming from {start}s with {span}s of audio remaining",
                   start=f"{s:.1f}", span=f"{span:.1f}"))
        result = asr.transcribe(wav, o, on_segment=on_segment, cancel=job.cancel)
        if job.cancel.is_set():
            raise RuntimeError("cancelled")
        job.log(tr("识别设备：{device} · {ctype}",
                   "Device: {device} · {ctype}",
                   device=str(result.get("device") or "cpu").upper(),
                   ctype=result.get("compute_type") or ""))
        if result.get("fallback"):
            job.log(tr("未使用 GPU：{fallback}", "GPU not used: {fallback}",
                       fallback=result["fallback"]))
        cues = []
        for c in result.get("cues") or []:
            cs = round(float(c.get("start") or 0) + s, 3)
            ce = round(float(c.get("end") or 0) + s, 3)
            if ce <= s + 0.02:
                continue
            if cs < s:
                cs = s
            if e > 0:
                ce = min(ce, e)
            if ce <= cs:
                continue
            c = {**c, "start": cs, "end": ce}
            cues.append(c)
        if opts.get("auto_split", True):
            cues = subtitles.split_long(cues, float(opts.get("auto_split_sec") or 8.0), 26)
        job.progress(1.0, tr("识别完成", "Recognition complete"))
        job.done(
            cues=cues,
            text="".join(c.get("text") or "" for c in cues),
            start=s,
            end=e,
            device=result.get("device"),
            compute_type=result.get("compute_type"),
            requested_device=result.get("requested_device"),
            fallback=result.get("fallback"),
        )
    except Exception as e:
        job.error(tr("已取消", "Cancelled") if str(e) == "cancelled" else str(e))
    finally:
        try:
            if os.path.isfile(wav):
                os.remove(wav)
        except Exception:
            pass


@app.post("/api/jobs/resume")
def start_resume():
    data = request.get_json(force=True) or {}
    video = data.get("path") or ""
    if not os.path.isfile(video):
        return jsonify({"ok": False, "error": tr("视频不存在", "Video not found")}), 400
    mid = (data.get("model") or config.load().get("model") or "large-v3")
    if not models_registry.is_installed(mid):
        return jsonify({"ok": False, "error": tr(
            "模型 {mid} 未安装，请先在「模型」里下载",
            "Model {mid} is not installed. Download it under Models first.",
            mid=mid,
        )}), 400
    start = float(data.get("start") or 0)
    if start <= 0.01:
        return jsonify({"ok": False, "error": tr(
            "没有可继续的识别进度", "There is no recognition progress to resume",
        )}), 400
    opts = _opts_from(data)
    prompt = (data.get("prompt") or "").strip()[:600]
    job = _start(_resume_worker, video, opts, start, float(data.get("end") or 0), prompt, kind="resume")
    return jsonify({"ok": True, "job": job.id})


def _retranscribe_worker(job: Job, video: str, start: float, end: float, opts: dict, prompt: str):
    wav = os.path.join(paths.TEMP_DIR, f"clip_{job.id}.wav")
    try:
        pad = 0.35
        s = max(0.0, start - pad)
        e = max(s + 0.6, end + pad)
        job.progress(0.05, tr("截取音频…", "Extracting audio…"))
        media.extract_wav(video, wav, start=s, end=e)
        if job.cancel.is_set():
            raise RuntimeError("cancelled")
        o = dict(opts)
        if prompt:
            o["initial_prompt"] = prompt
        o["condition_on_previous_text"] = False
        o["vad"] = False
        job.progress(0.2, tr("重新识别…", "Re-recognizing…"))
        res = asr.transcribe(wav, o, cancel=job.cancel)
        if res.get("fallback"):
            job.log(tr("未使用 GPU：{fallback}", "GPU not used: {fallback}",
                       fallback=res["fallback"]))
        span = e - s
        cues = []
        for c in res["cues"]:
            # 兜底：万一抽出来的音频比要的片段长，超出的句子直接丢掉，
            # 免得重识别一句却把后面几十秒的台词全塞进来
            if c["start"] > span + 0.5:
                continue
            c["start"] = round(c["start"] + s, 3)
            c["end"] = round(min(c["end"], span) + s, 3)
            cues.append(c)
        text = "".join(c["text"] for c in cues).strip()
        job.done(text=text, cues=cues, start=s, end=e)
    except Exception as e:
        job.error(tr("已取消", "Cancelled") if str(e) == "cancelled" else str(e))
    finally:
        try:
            if os.path.isfile(wav):
                os.remove(wav)
        except Exception:
            pass


@app.post("/api/jobs/retranscribe")
def start_retranscribe():
    data = request.get_json(force=True) or {}
    video = data.get("path") or ""
    if not os.path.isfile(video):
        return jsonify({"ok": False, "error": tr("视频不存在", "Video not found")}), 400
    opts = _opts_from(data)
    job = _start(
        _retranscribe_worker, video,
        float(data.get("start") or 0), float(data.get("end") or 0),
        opts, data.get("prompt") or "", kind="retranscribe",
    )
    return jsonify({"ok": True, "job": job.id})


# ---------------------------------------------------------------- burn / export / models / ai

def _burn_worker(job: Job, video: str, cues: list, out: str, style: dict, bilingual: bool, soft: bool):
    srt_path = os.path.join(paths.TEMP_DIR, f"burn_{job.id}.srt")
    try:
        with open(srt_path, "w", encoding="utf-8-sig") as f:
            f.write(subtitles.to_srt(cues, bilingual))
        info = media.probe(video)
        job.progress(0.01, tr("开始合成…", "Starting video compose…"))
        media.burn(video, srt_path, out, style, float(info.get("duration") or 0),
                   progress=lambda p: job.progress(p, tr("合成中…", "Compositing…")),
                   cancel=job.cancel,
                   soft=soft, log=job.log)
        job.done(path=out)
    except Exception as e:
        job.error(tr("已取消", "Cancelled") if str(e) == "cancelled" else str(e))
    finally:
        try:
            os.remove(srt_path)
        except Exception:
            pass


@app.post("/api/jobs/burn")
def start_burn():
    data = request.get_json(force=True) or {}
    video = data.get("path") or ""
    out = data.get("out") or ""
    cues = data.get("cues") or []
    if not os.path.isfile(video):
        return jsonify({"ok": False, "error": tr("视频不存在", "Video not found")}), 400
    if not cues:
        return jsonify({"ok": False, "error": tr("没有字幕内容", "No subtitle content")}), 400
    if not out:
        return jsonify({"ok": False, "error": tr("请指定输出文件", "Choose an output file")}), 400
    cfg = config.load()
    style = {**cfg.get("burn", {}), **(data.get("style") or {})}
    job = _start(_burn_worker, video, cues, out, style,
                 bool(data.get("bilingual")), bool(style.get("soft")), kind="burn")
    return jsonify({"ok": True, "job": job.id})


@app.post("/api/import")
def import_subtitle():
    data = request.get_json(force=True) or {}
    path = data.get("path") or ""
    if not os.path.isfile(path):
        return jsonify({"ok": False, "error": tr(
            "文件不存在: {path}", "File not found: {path}", path=path,
        )}), 400
    try:
        cues = subtitles.load_subtitle_file(path)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    return jsonify({"ok": True, "cues": cues, "count": len(cues)})


@app.post("/api/export")
def do_export():
    data = request.get_json(force=True) or {}
    cues = data.get("cues") or []
    fmt = (data.get("format") or "srt").lower()
    out = data.get("path") or ""
    if not out:
        return jsonify({"ok": False, "error": tr("请指定输出路径", "Choose an output path")}), 400
    opts = dict(data.get("options") or {})
    if fmt == "docx":
        opts = {**config.load().get("docx", {}), **opts}
    try:
        subtitles.export(cues, out, fmt, opts)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    return jsonify({"ok": True, "path": out})


def _model_worker(job: Job, mid: str):
    state = {"t": time.time(), "done": 0, "speed": 0.0}

    def _mb(n: int) -> float:
        return n / 1048576.0

    try:
        def prog(stage, done, total):
            if stage != "download":
                job.progress(1.0, tr("完成", "Done"))
                return
            total = max(1, total)
            pct = min(1.0, done / total)
            now = time.time()
            dt = now - state["t"]
            if dt >= 0.5:                       # 平滑一下瞬时速度，避免数字乱跳
                inst = max(0.0, (done - state["done"]) / dt) / 1048576.0
                state["speed"] = inst if not state["speed"] else state["speed"] * 0.65 + inst * 0.35
                state["t"], state["done"] = now, done
            speed = state["speed"]
            text = tr("下载中 {done} / {total} MB · {pct}%",
                      "Downloading {done} / {total} MB · {pct}%",
                      done=f"{_mb(done):.0f}", total=f"{_mb(total):.0f}",
                      pct=f"{pct * 100:.0f}")
            if speed > 0.05:
                text += tr(" · {speed} MB/s", " · {speed} MB/s", speed=f"{speed:.1f}")
                left = (total - done) / 1048576.0 / speed
                if 0 < left < 86400:
                    if left >= 60:
                        text += tr(" · 剩余约 {min} 分", " · about {min} min left",
                                   min=f"{left / 60:.0f}")
                    else:
                        text += tr(" · 剩余约 {sec} 秒", " · about {sec} s left",
                                   sec=f"{left:.0f}")
            job.progress(pct, text)

        job.progress(0.01, tr("准备下载（解析文件列表）…",
                              "Preparing download (resolving file list)…"))
        job.log(tr("开始下载模型 {mid}", "Starting model download {mid}", mid=mid))
        path = models_registry.download(mid, prog, cancel=job.cancel)
        job.done(path=path)
    except Exception as e:
        job.error(tr("已取消", "Cancelled") if str(e) == "cancelled" else str(e))


@app.post("/api/jobs/model")
def start_model_download():
    data = request.get_json(force=True) or {}
    mid = data.get("id") or ""
    if not models_registry.by_id(mid):
        return jsonify({"ok": False, "error": tr("未知模型", "Unknown model")}), 400
    job = _start(_model_worker, mid, kind="model")
    return jsonify({"ok": True, "job": job.id})


def _cuda_worker(job: Job):
    try:
        if not gpu.status().get("driver"):
            raise RuntimeError(tr("未检测到 NVIDIA 显卡驱动", "No NVIDIA GPU driver detected"))
        job.progress(0.01, tr("准备下载 CUDA 运行库…", "Preparing CUDA runtime download…"))
        st = gpu.install_cublas(
            progress=lambda p, text: job.progress(p, text),
            cancel=job.cancel,
            log=job.log,
        )
        if not st.get("ready"):
            raise RuntimeError(tr("CUDA 运行库安装后仍无法启用",
                                  "CUDA runtime is still unavailable after installation"))
        job.progress(1.0, tr("CUDA 运行库就绪", "CUDA runtime ready"))
        job.done(status=st)
    except Exception as e:
        job.error(tr("已取消", "Cancelled") if str(e) == "cancelled" else str(e))


@app.post("/api/jobs/cuda")
def start_cuda_install():
    if not gpu.status().get("driver"):
        return jsonify({"ok": False, "error": tr(
            "未检测到 NVIDIA 显卡驱动", "No NVIDIA GPU driver detected",
        )}), 400
    job = _start(_cuda_worker, kind="cuda")
    return jsonify({"ok": True, "job": job.id})


@app.post("/api/model/remove")
def remove_model():
    data = request.get_json(force=True) or {}
    models_registry.remove_model(data.get("id") or "")
    return jsonify({"ok": True})


def _ai_worker(job: Job, cues: list, cfg: dict, mode: str, target: str, start: int, end: int):
    try:
        result = ai_mod.process(
            cues, cfg, mode=mode, target_lang=target, start_index=start, end_index=end,
            progress=lambda p, n, t: job.progress(
                p, tr("AI 处理中 {n}/{t}", "AI processing {n}/{t}", n=n, t=t)),
            on_warn=lambda msg: job.log(msg, "warn"),
            context=config.load().get("initial_prompt") or "",
        )
        fixes = glossary.rules()
        job.done(items={str(k): glossary.apply(v, fixes) for k, v in result.items()})
    except Exception as e:
        job.error(str(e))


@app.post("/api/jobs/ai")
def start_ai():
    data = request.get_json(force=True) or {}
    cfg = {**config.load().get("ai", {}), **(data.get("ai") or {})}
    cues = data.get("cues") or []
    if not cues:
        return jsonify({"ok": False, "error": tr("没有字幕", "No subtitles")}), 400
    mode = data.get("mode") or "polish"
    job = _start(_ai_worker, cues, cfg, mode, data.get("target_lang") or "English",
                 int(data.get("start") or 0), int(data.get("end") if data.get("end") is not None else len(cues)),
                 kind="ai")
    return jsonify({"ok": True, "job": job.id})


def _compose_worker(job: Job, cues: list, cfg: dict):
    try:
        paras = ai_mod.compose(
            cues, cfg,
            progress=lambda p, n, t: job.progress(
                max(0.02, p * 0.98),
                tr("AI 整理中… {n}/{t} 段", "AI composing… {n}/{t} sections", n=n, t=t)),
            on_warn=lambda msg: job.log(msg, "warn"),
            context=config.load().get("initial_prompt") or "",
        )
        fixes = glossary.rules()
        paras = [glossary.apply(p, fixes) for p in paras]
        if not paras:
            raise RuntimeError(tr("AI 没有返回内容", "AI returned no content"))
        job.done(paragraphs=paras, text="\n\n".join(paras), chars=sum(len(p) for p in paras))
    except Exception as e:
        job.error(str(e))


@app.post("/api/jobs/compose")
def start_compose():
    """把逐条字幕整理成文章式段落稿（供 Word/TXT 导出用）。"""
    data = request.get_json(force=True) or {}
    cues = data.get("cues") or []
    if not cues:
        return jsonify({"ok": False, "error": tr("没有字幕", "No subtitles")}), 400
    cfg = {**config.load().get("ai", {}), **(data.get("ai") or {})}
    job = _start(_compose_worker, cues, cfg, kind="compose")
    return jsonify({"ok": True, "job": job.id})


@app.post("/api/ai/test")
def ai_test():
    cfg = {**config.load().get("ai", {}), **(request.get_json(force=True) or {}).get("ai", {})}
    try:
        return jsonify({"ok": True, "reply": ai_mod.test(cfg)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@app.post("/api/ai/models")
def ai_models():
    """List the model ids the configured endpoint offers (GET /models)."""
    cfg = {**config.load().get("ai", {}), **(request.get_json(force=True) or {}).get("ai", {})}
    try:
        models = ai_mod.list_models(cfg)
        return jsonify({"ok": True, "models": models, "url": ai_mod.models_url(cfg)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


# ---------------------------------------------------------------- jobs plumbing

@app.get("/api/jobs/<job_id>/stream")
def job_stream(job_id):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"ok": False, "error": tr("job 不存在", "Job not found")}), 404
    return _sse(job)


@app.post("/api/jobs/<job_id>/cancel")
def job_cancel(job_id):
    job = JOBS.get(job_id)
    if not job:
        return jsonify({"ok": False, "error": tr("job 不存在", "Job not found")}), 404
    job.cancel.set()
    return jsonify({"ok": True})


# ---------------------------------------------------------------- project files

HISTORY_MAX = 20
HISTORY_GAP = 60.0


def _project_path(video: str) -> str:
    return os.path.splitext(os.path.abspath(video))[0] + ".ssub.json"


def _history_dir(video: str) -> str:
    key = hashlib.md5(os.path.abspath(video).encode("utf-8", "ignore")).hexdigest()
    return paths.ensure_dir(os.path.join(paths.PROJECTS_DIR, key))


def _history_files(video: str) -> list:
    folder = _history_dir(video)
    files = []
    for name in os.listdir(folder):
        if not (name.startswith("backup_") and name.endswith(".json")):
            continue
        p = os.path.join(folder, name)
        if os.path.isfile(p):
            st = os.stat(p)
            files.append({"name": name, "time": st.st_mtime, "size": st.st_size, "path": p})
    files.sort(key=lambda x: x["time"], reverse=True)
    return files


def _backup_project(video: str, force: bool = False) -> str:
    src = _project_path(video)
    if not os.path.isfile(src):
        return ""
    files = _history_files(video)
    if not force and files and time.time() - files[0]["time"] < HISTORY_GAP:
        return ""
    folder = _history_dir(video)
    dest = os.path.join(folder, f"backup_{time.time_ns()}.json")
    shutil.copy2(src, dest)
    for item in _history_files(video)[HISTORY_MAX:]:
        try:
            os.remove(item["path"])
        except Exception:
            pass
    return dest


@app.post("/api/project/save")
def project_save():
    data = request.get_json(force=True) or {}
    video = data.get("path") or ""
    project = data.get("project") or {}
    if not video:
        return jsonify({"ok": False, "error": tr("缺少视频路径", "Missing video path")}), 400
    dest = (data.get("dest") or "").strip()
    if dest:
        out = os.path.abspath(dest)
        if not out.lower().endswith(".ssub.json"):
            out += ".ssub.json"
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    else:
        out = _project_path(video)
        try:
            _backup_project(video)
        except Exception:
            pass
    try:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(project, f, ensure_ascii=False, indent=1)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    return jsonify({"ok": True, "path": out})


@app.get("/api/project/load")
def project_load():
    video = request.args.get("path", "")
    if not video:
        return jsonify({"ok": False}), 400
    p = _project_path(video)
    if not os.path.isfile(p):
        return jsonify({"ok": True, "project": None})
    try:
        with open(p, "r", encoding="utf-8") as f:
            return jsonify({"ok": True, "project": json.load(f), "path": p})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/api/project/history")
def project_history():
    video = request.args.get("path", "")
    if not video:
        return jsonify({"ok": False}), 400
    items = [
        {"name": item["name"], "time": item["time"], "size": item["size"]}
        for item in _history_files(video)
    ]
    return jsonify({"ok": True, "items": items})


@app.post("/api/project/restore")
def project_restore():
    data = request.get_json(force=True) or {}
    video = data.get("path") or ""
    name = os.path.basename(data.get("name") or "")
    if not video or not name:
        return jsonify({"ok": False, "error": tr("缺少参数", "Missing parameters")}), 400
    src = os.path.join(_history_dir(video), name)
    if not (name.startswith("backup_") and name.endswith(".json") and os.path.isfile(src)):
        return jsonify({"ok": False, "error": tr("历史版本不存在", "History version not found")}), 404
    try:
        with open(src, "r", encoding="utf-8") as f:
            project = json.load(f)
        _backup_project(video, force=True)
        out = _project_path(video)
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(project, f, ensure_ascii=False, indent=1)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    return jsonify({"ok": True, "project": project, "path": out})


@app.post("/api/cache/clear")
def cache_clear():
    with JOBS_LOCK:
        if any(not job.finished for job in JOBS.values()):
            return jsonify({"ok": False, "error": tr(
                "有任务正在运行，稍后再清理", "A job is running; try clearing again later",
            )}), 400
    freed = 0
    try:
        for name in os.listdir(paths.TEMP_DIR):
            p = os.path.join(paths.TEMP_DIR, name)
            try:
                if os.path.isdir(p):
                    for root, _dirs, files in os.walk(p):
                        for fn in files:
                            try:
                                freed += os.path.getsize(os.path.join(root, fn))
                            except Exception:
                                pass
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    freed += os.path.getsize(p)
                    os.remove(p)
            except Exception:
                pass
    finally:
        paths.ensure_dir(THUMB_DIR)
        paths.ensure_dir(WAVE_DIR)
    return jsonify({"ok": True, "freed": freed})


@app.get("/")
def index():
    return send_file(os.path.join(paths.STATIC_DIR, "index.html"))
