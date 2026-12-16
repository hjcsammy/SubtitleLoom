"""Detect the CUDA runtime used by CTranslate2 and expose a local DLL folder."""
import hashlib
import os
import shutil
import site
import time
import zipfile

from . import paths
from .i18n import tr


CUDA_DIR = os.path.join(paths.DATA_DIR, "cuda")

# CTranslate2 4.x is built against CUDA 12.  Whisper inference needs cuBLAS;
# cuDNN is not required (the bundled cuBLAS pulls in cublasLt).
REQUIRED_LIBS = (
    ("cuBLAS", "cublas64_12.dll"),
    ("cuBLAS", "cublasLt64_12.dll"),
)

CUBLAS_PACKAGE = "nvidia-cublas-cu12"
CUBLAS_VERSION = "12.9.2.10"

_activated = False
_handle = None


def _driver_present() -> bool:
    try:
        if os.name != "nt":
            return os.path.exists("/dev/nvidia0")
        sys32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
        return os.path.isfile(os.path.join(sys32, "nvcuda.dll"))
    except Exception:
        return False


def _site_dirs() -> list:
    dirs = []
    try:
        roots = list(site.getsitepackages())
    except Exception:
        roots = []
    try:
        user = site.getusersitepackages()
        if user:
            roots.append(user)
    except Exception:
        pass
    for root in roots:
        for pkg in ("cublas", "cudnn", "cuda_runtime"):
            p = os.path.join(root, "nvidia", pkg, "bin")
            if os.path.isdir(p):
                dirs.append(p)
    return dirs


def search_dirs() -> list:
    dirs = [CUDA_DIR]
    if os.name == "nt":
        dirs.append(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32"))
    cuda_path = os.environ.get("CUDA_PATH")
    if cuda_path:
        dirs.append(os.path.join(cuda_path, "bin"))
    for part in os.environ.get("PATH", "").split(os.pathsep):
        if part and part not in dirs:
            dirs.append(part)
    for part in _site_dirs():
        if part not in dirs:
            dirs.append(part)
    return dirs


def find_lib(name: str) -> str:
    for folder in search_dirs():
        candidate = os.path.join(folder, name)
        if os.path.isfile(candidate):
            return candidate
    return ""


def activate() -> None:
    """Make DLLs under data/cuda visible to subsequent LoadLibrary calls."""
    global _activated, _handle
    if _activated:
        return
    if os.name != "nt" or not os.path.isdir(CUDA_DIR):
        return
    try:
        _handle = os.add_dll_directory(CUDA_DIR)
    except Exception:
        _handle = None
    os.environ["PATH"] = CUDA_DIR + os.pathsep + os.environ.get("PATH", "")
    _activated = True


def status() -> dict:
    libs = {}
    missing = []
    for _group, name in REQUIRED_LIBS:
        found = find_lib(name)
        libs[name] = found
        if not found:
            missing.append(name)
    driver = _driver_present()
    return {
        "driver": driver,
        "ready": bool(driver and not missing),
        "libs": libs,
        "missing": missing,
        "dir": CUDA_DIR if os.path.isdir(CUDA_DIR) else "",
        "local": bool(os.path.isdir(CUDA_DIR) and any(os.path.isfile(os.path.join(CUDA_DIR, n)) for _, n in REQUIRED_LIBS)),
    }


def ready() -> bool:
    return bool(status()["ready"])


def _wheel_info() -> tuple:
    import requests

    url = f"https://pypi.org/pypi/{CUBLAS_PACKAGE}/{CUBLAS_VERSION}/json"
    resp = requests.get(url, timeout=(20, 60))
    resp.raise_for_status()
    data = resp.json()
    for item in data.get("urls") or []:
        name = item.get("filename") or ""
        if name.endswith(".whl") and "win_amd64" in name:
            return item.get("url"), name, int(item.get("size") or 0), str((item.get("digests") or {}).get("sha256") or "")
    raise RuntimeError(tr("找不到 Windows 版 cuBLAS 运行库",
                          "Could not find the Windows cuBLAS runtime package"))


def _report(progress, value, text):
    if progress:
        try:
            progress(max(0.0, min(0.999, value)), text)
        except Exception:
            pass


def _download(url, dest, size, sha, progress, cancel, log):
    import requests

    for attempt in range(1, 5):
        if cancel is not None and cancel.is_set():
            raise RuntimeError("cancelled")
        downloaded = os.path.getsize(dest) if os.path.isfile(dest) else 0
        if size and downloaded > size:
            downloaded = 0
            try:
                os.remove(dest)
            except Exception:
                pass
        if size and downloaded == size:
            break
        headers = {"Range": f"bytes={downloaded}-"} if downloaded else {}
        try:
            with requests.get(url, headers=headers, stream=True, timeout=(30, 90)) as resp:
                if resp.status_code == 416 and size and downloaded == size:
                    break
                resp.raise_for_status()
                mode = "ab" if downloaded and resp.status_code == 206 else "wb"
                if mode == "wb":
                    downloaded = 0
                with open(dest, mode) as f:
                    last = 0
                    for chunk in resp.iter_content(chunk_size=1024 * 1024):
                        if cancel is not None and cancel.is_set():
                            raise RuntimeError("cancelled")
                        if not chunk:
                            continue
                        f.write(chunk)
                        downloaded += len(chunk)
                        if size and downloaded - last >= 8 * 1024 * 1024:
                            last = downloaded
                            _report(progress, 0.02 + 0.78 * min(1.0, downloaded / size),
                                    tr("下载 cuBLAS {done} / {total} MB",
                                       "Downloading cuBLAS {done} / {total} MB",
                                       done=f"{downloaded / 1048576:.0f}",
                                       total=f"{size / 1048576:.0f}"))
            if not size or downloaded >= size:
                break
            if attempt == 4:
                raise RuntimeError(tr("下载不完整", "Incomplete download"))
        except Exception as exc:
            if cancel is not None and cancel.is_set():
                raise RuntimeError("cancelled")
            if attempt == 4:
                raise RuntimeError(tr("下载 cuBLAS 失败：{err}", "cuBLAS download failed: {err}", err=exc))
            if log:
                log(tr("下载中断，正在重试（{attempt}/4）：{err}",
                       "Download interrupted; retrying ({attempt}/4): {err}",
                       attempt=attempt, err=exc))
            time.sleep(1)
    if sha:
        digest = hashlib.sha256()
        with open(dest, "rb") as f:
            for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest().lower() != sha.lower():
            try:
                os.remove(dest)
            except Exception:
                pass
            raise RuntimeError(tr("CUDA 运行库下载校验失败，请重试",
                                  "CUDA runtime download failed verification; try again"))


def install_cublas(progress=None, cancel=None, log=None, wheel_path=None) -> dict:
    """Download the NVIDIA cuBLAS wheel and place the two DLLs in data/cuda."""
    if ready():
        return status()
    os.makedirs(CUDA_DIR, exist_ok=True)
    downloaded_file = ""
    wheel = ""
    if wheel_path and os.path.isfile(wheel_path):
        wheel = wheel_path
    else:
        _report(progress, 0.01, tr("获取 CUDA 运行库下载地址…", "Resolving CUDA runtime download URL…"))
        url, name, size, sha = _wheel_info()
        if log:
            log(tr("下载 {name}（{size} MB）", "Downloading {name} ({size} MB)",
                   name=name, size=f"{size / 1048576:.0f}"))
        wheel = os.path.join(paths.TEMP_DIR, name)
        downloaded_file = wheel
        _report(progress, 0.02, tr("开始下载 cuBLAS…", "Starting cuBLAS download…"))
        _download(url, wheel, size, sha, progress, cancel, log)
    _report(progress, 0.84, tr("解压 CUDA 运行库…", "Extracting CUDA runtime…"))
    wanted = {name for _group, name in REQUIRED_LIBS}
    extracted = set()
    try:
        with zipfile.ZipFile(wheel) as zf:
            names = [n for n in zf.namelist() if os.path.basename(n) in wanted and n.lower().endswith(".dll")]
            for idx, name in enumerate(names):
                if cancel is not None and cancel.is_set():
                    raise RuntimeError("cancelled")
                dest = os.path.join(CUDA_DIR, os.path.basename(name))
                part = dest + ".part"
                with zf.open(name) as src, open(part, "wb") as dst:
                    shutil.copyfileobj(src, dst, length=8 * 1024 * 1024)
                os.replace(part, dest)
                extracted.add(os.path.basename(name))
                _report(progress, 0.85 + 0.13 * (idx + 1) / max(1, len(names)),
                        tr("解压 {name}…", "Extracting {name}…", name=os.path.basename(name)))
    finally:
        if downloaded_file:
            try:
                os.remove(downloaded_file)
            except Exception:
                pass
    missing = [name for name in wanted if name not in extracted]
    if missing:
        raise RuntimeError(tr("CUDA 运行库压缩包缺少：", "CUDA runtime archive is missing: ") + ", ".join(missing))
    activate()
    _report(progress, 0.99, tr("CUDA 运行库已解压", "CUDA runtime extracted"))
    return status()
