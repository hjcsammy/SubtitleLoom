"""Locale loading for the web UI — same shape as RipPatch: dotted keys + @name/@short."""
import json
import os
import threading

LOCALES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "locales")
DEFAULT = "zh-Hans"

_lock = threading.Lock()
_cache: dict[str, dict] = {}
_lang_lock = threading.Lock()
_current_lang = DEFAULT


def _normalise(lang: str | None) -> str:
    return "en" if str(lang or "").strip().lower().startswith("en") else DEFAULT


def set_current(lang: str | None) -> None:
    """Remember the UI language for background jobs and API errors."""
    global _current_lang
    if not lang:
        return
    with _lang_lock:
        _current_lang = _normalise(lang)


def current() -> str:
    with _lang_lock:
        return _current_lang


def tr(zh: str, en: str, **params) -> str:
    """Pick a backend message for the current UI language and fill {placeholders}."""
    text = en if current() == "en" else zh
    for name, value in params.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def _load(code: str) -> dict:
    with _lock:
        if code not in _cache:
            with open(os.path.join(LOCALES_DIR, f"{code}.json"), encoding="utf-8") as f:
                _cache[code] = json.load(f)
        return _cache[code]


def available() -> list:
    out = []
    for name in sorted(os.listdir(LOCALES_DIR)):
        if not name.endswith(".json"):
            continue
        code = name[:-5]
        data = _load(code)
        out.append({"code": code, "name": data.get("@name", code), "short": data.get("@short", code)})
    return out


def payload(lang: str | None = None) -> dict:
    """Language list + the string pack for one language (missing keys fall back to the default)."""
    langs = available()
    codes = {item["code"] for item in langs}
    code = lang if lang in codes else DEFAULT
    strings = {k: v for k, v in _load(DEFAULT).items() if not k.startswith("@")}
    if code != DEFAULT:
        strings.update({k: v for k, v in _load(code).items() if not k.startswith("@")})
    return {"language": code, "languages": langs, "strings": strings}
