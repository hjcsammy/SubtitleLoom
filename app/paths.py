"""Path helpers: works both from source and from a PyInstaller bundle."""
import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))


def app_dir() -> str:
    """Directory that holds the exe (or the project root when running from source)."""
    if FROZEN:
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def resource_dir() -> str:
    """Directory of bundled read-only resources."""
    if FROZEN:
        return getattr(sys, "_MEIPASS", app_dir())
    return app_dir()


def ensure_dir(path: str) -> str:
    os.makedirs(path, exist_ok=True)
    return path


MODELS_DIR = os.path.join(app_dir(), "models")
DATA_DIR = ensure_dir(os.path.join(app_dir(), "data"))
STATIC_DIR = os.path.join(resource_dir(), "static")
if not os.path.isdir(STATIC_DIR):
    STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
CONFIG_PATH = os.path.join(DATA_DIR, "settings.json")
PROJECTS_DIR = ensure_dir(os.path.join(DATA_DIR, "projects"))
TEMP_DIR = ensure_dir(os.path.join(DATA_DIR, "temp"))


def _candidate_ffmpeg(name: str) -> list:
    cands = [
        os.path.join(app_dir(), "vendor", name),
        os.path.join(resource_dir(), "vendor", name),
    ]
    return cands


def ffmpeg_path() -> str:
    for c in _candidate_ffmpeg("ffmpeg.exe"):
        if os.path.isfile(c):
            return c
    # fall back to PATH
    from shutil import which

    return which("ffmpeg") or "ffmpeg"


def ffprobe_path() -> str:
    for c in _candidate_ffmpeg("ffprobe.exe"):
        if os.path.isfile(c):
            return c
    from shutil import which

    return which("ffprobe") or "ffprobe"
