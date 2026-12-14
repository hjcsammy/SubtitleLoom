"""Model catalog + resumable parallel downloader (ModelScope primary)."""
import json
import os
import shutil
import threading
import time
import urllib.parse
import urllib.request

from . import paths

MODELSCOPE_API = "https://www.modelscope.cn/api/v1/models/{repo}/repo/files?Revision=master"
MODELSCOPE_FILE = "https://www.modelscope.cn/api/v1/models/{repo}/repo?Revision=master&FilePath={path}"
HF_API = "https://huggingface.co/api/models/{repo}/tree/main"
HF_FILE = "https://huggingface.co/{repo}/resolve/main/{path}"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SubtitleStudio/1.0"

CATALOG = [
    {"id": "tiny", "label": "Tiny · 75MB · 最快，质量一般", "repo": "pengzhendong/faster-whisper-tiny", "hf": "Systran/faster-whisper-tiny", "mb": 72},
    {"id": "base", "label": "Base · 140MB · 快", "repo": "pengzhendong/faster-whisper-base", "hf": "Systran/faster-whisper-base", "mb": 138},
    {"id": "small", "label": "Small · 460MB · 均衡", "repo": "pengzhendong/faster-whisper-small", "hf": "Systran/faster-whisper-small", "mb": 461},
    {"id": "medium", "label": "Medium · 1.5GB · 质量好", "repo": "pengzhendong/faster-whisper-medium", "hf": "Systran/faster-whisper-medium", "mb": 1457},
    {"id": "large-v3", "label": "Large-v3 · 2.9GB · 质量最好（推荐）", "repo": "keepitsimple/faster-whisper-large-v3", "hf": "Systran/faster-whisper-large-v3", "mb": 2944},
]

SKIP = {".gitattributes", "README.md", "example", "fig", ".gitignore"}


def catalog():
    out = []
    for m in CATALOG:
        p = model_path(m["id"])
        out.append({**m, "installed": is_installed(m["id"]), "path": p})
    return out


def by_id(mid: str):
    for m in CATALOG:
        if m["id"] == mid:
            return m
    return None


def model_path(mid: str) -> str:
    return os.path.join(paths.MODELS_DIR, mid)


def is_installed(mid: str) -> bool:
    d = model_path(mid)
    if not os.path.isdir(d):
        return False
    return os.path.isfile(os.path.join(d, "model.bin")) and os.path.isfile(os.path.join(d, "config.json"))


def _fetch_json(url: str, timeout: int = 30):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _size_of(url: str) -> int:
    req = urllib.request.Request(url, headers={"Range": "bytes=0-0", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        cr = r.headers.get("Content-Range", "")
        if "/" in cr:
            return int(cr.split("/")[-1])
        return int(r.headers.get("Content-Length", "0"))


def _fetch_range(url: str, start: int, end: int, out_path: str, cancel: threading.Event | None, retries: int = 8):
    for attempt in range(retries):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("cancelled")
        try:
            got = os.path.getsize(out_path) if os.path.exists(out_path) else 0
            s = start + got
            if s > end:
                return
            req = urllib.request.Request(url, headers={"Range": f"bytes={s}-{end}", "User-Agent": UA})
            with urllib.request.urlopen(req, timeout=300) as r, open(out_path, "ab") as f:
                while True:
                    if cancel is not None and cancel.is_set():
                        raise RuntimeError("cancelled")
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
            if os.path.getsize(out_path) >= end - start + 1:
                return
        except RuntimeError:
            raise
        except Exception:
            time.sleep(1.5 + attempt * 1.5)
    raise RuntimeError(f"下载失败: bytes {start}-{end}")


def _hf_plan(repo: str):
    tree = _fetch_json(HF_API.format(repo=repo))
    plan = []
    for item in tree:
        if item.get("type") != "file":
            continue
        name = item.get("path", "")
        if not name or name in SKIP or "/" in name:
            continue
        plan.append((name, HF_FILE.format(repo=repo, path=urllib.parse.quote(name)), int(item.get("size") or 0)))
    return plan


def _ms_plan(repo: str):
    listing = _fetch_json(MODELSCOPE_API.format(repo=repo))
    names = [f["Name"] for f in listing.get("Data", {}).get("Files", [])
             if f.get("Name") and f.get("Name") not in SKIP and f.get("Type") != "tree"]
    plan = []
    for name in names:
        url = MODELSCOPE_FILE.format(repo=repo, path=urllib.parse.quote(name))
        plan.append((name, url, _size_of(url)))
    return plan




def _fetch_file(url: str, dest: str, size: int, on_bytes, cancel, stall_timeout: float = 90.0):
    """Single-stream download for small files."""
    tmp = dest + ".tmp"
    last = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r, open(tmp, "wb") as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise RuntimeError("cancelled")
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            on_bytes(len(b))
            last = time.time()
    if os.path.getsize(tmp) != size:
        os.remove(tmp)
        raise RuntimeError("大小校验失败")
    os.replace(tmp, dest)


def _fetch_chunks(url: str, dest: str, size: int, on_bytes, cancel, workers: int,
                  stall_timeout: float = 120.0, tag: str = ""):
    """Chunked parallel download with resume; raises 'stalled' when no progress."""
    part_dir = dest + (f".parts_{tag}" if tag else ".parts")
    os.makedirs(part_dir, exist_ok=True)
    chunk = 2 << 20
    ranges = [(s, min(s + chunk - 1, size - 1)) for s in range(0, size, chunk)]
    queue = [r for r in ranges
             if not (os.path.exists(os.path.join(part_dir, f"{r[0]}-{r[1]}")) and
                     os.path.getsize(os.path.join(part_dir, f"{r[0]}-{r[1]}")) == r[1] - r[0] + 1)]
    qlock = threading.Lock()
    err = []
    last_progress = [time.time()]
    stop = threading.Event()

    def worker():
        while not stop.is_set():
            if cancel is not None and cancel.is_set():
                err.append(RuntimeError("cancelled"))
                return
            with qlock:
                if not queue:
                    return
                s, e = queue.pop(0)
            p = os.path.join(part_dir, f"{s}-{e}")
            before = os.path.getsize(p) if os.path.exists(p) else 0
            try:
                _fetch_range(url, s, e, p, cancel)
            except RuntimeError as ex:
                err.append(ex)
                return
            after = os.path.getsize(p)
            on_bytes(after - before)
            last_progress[0] = time.time()

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
    for t in threads:
        t.start()
    while True:
        alive = False
        for t in threads:
            t.join(0.2)
            if t.is_alive():
                alive = True
        if not alive:
            break
        if time.time() - last_progress[0] > stall_timeout:
            stop.set()
            raise RuntimeError("stalled")
    if err:
        raise err[0]
    if queue:
        raise RuntimeError("stalled")

    with open(dest, "wb") as out:
        for s, e in ranges:
            p = os.path.join(part_dir, f"{s}-{e}")
            if not os.path.exists(p):
                raise RuntimeError("stalled")
            with open(p, "rb") as f:
                shutil.copyfileobj(f, out, 1 << 22)
    got = os.path.getsize(dest)
    if got != size:
        os.remove(dest)
        raise RuntimeError(f"大小校验失败 ({got} != {size})")
    shutil.rmtree(part_dir, ignore_errors=True)


def download(mid: str, progress, cancel: threading.Event | None = None, workers: int = 12) -> str:
    """Download a model into models/<id>. Tries HuggingFace then ModelScope; switches on stall."""
    meta = by_id(mid)
    if not meta:
        raise RuntimeError(f"未知模型: {mid}")
    if is_installed(mid):
        progress("done", 1, 1)
        return model_path(mid)

    dest = model_path(mid)
    os.makedirs(dest, exist_ok=True)

    builders = []
    if meta.get("hf"):
        builders.append(("HuggingFace", lambda: _hf_plan(meta["hf"])))
    builders.append(("ModelScope", lambda: _ms_plan(meta["repo"])))

    errors = []
    for source, builder in builders:
        try:
            plan = builder()
        except Exception as e:
            errors.append(f"{source}: {e}")
            continue
        if not plan:
            errors.append(f"{source}: 空文件列表")
            continue
        if "model.bin" not in [p[0] for p in plan]:
            errors.append(f"{source}: 缺少 model.bin")
            continue

        total = sum(p[2] for p in plan)
        done = [0]
        lock = threading.Lock()

        def report():
            progress("download", done[0], total)

        def add(n):
            with lock:
                done[0] += n
            report()

        report()
        try:
            for name, url, size in plan:
                target = os.path.join(dest, name)
                if os.path.exists(target) and os.path.getsize(target) == size:
                    add(size - 0)
                    continue
                if not size:
                    size = _size_of(url)
                if size <= 4 << 20 or name != "model.bin":
                    _fetch_file(url, target, size, add, cancel)
                else:
                    _fetch_chunks(url, target, size, add, cancel, workers, tag=source)
            progress("done", total, total)
            return dest
        except Exception as e:
            if cancel is not None and cancel.is_set():
                raise
            errors.append(f"{source}: {e}")
            continue

    raise RuntimeError("模型下载失败。" + "；".join(errors))


def remove_model(mid: str):
    d = model_path(mid)
    if os.path.isdir(d) and os.path.abspath(d).startswith(os.path.abspath(paths.MODELS_DIR)):
        shutil.rmtree(d, ignore_errors=True)
