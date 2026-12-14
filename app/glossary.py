"""User-defined term fixes: `错误=>正确` per line, applied after ASR and after AI polish."""
from . import config

_SEPS = ("=>", "->", "＝", "=")


def rules(raw: str | None = None) -> list[tuple[str, str]]:
    """Parse the glossary text. Blank lines and lines starting with # are ignored."""
    if raw is None:
        raw = config.load().get("glossary") or ""
    out: list[tuple[str, str]] = []
    for line in str(raw).splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        for sep in _SEPS:
            if sep in line:
                wrong, right = line.split(sep, 1)
                wrong, right = wrong.strip(), right.strip()
                if wrong and wrong != right:
                    out.append((wrong, right))
                break
    # 长的先替换，避免短词先命中把长词拆坏
    out.sort(key=lambda p: len(p[0]), reverse=True)
    return out


def apply(text: str, pairs: list[tuple[str, str]] | None = None) -> str:
    if not text:
        return text
    for wrong, right in (rules() if pairs is None else pairs):
        if wrong in text:
            text = text.replace(wrong, right)
    return text
