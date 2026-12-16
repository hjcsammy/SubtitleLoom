"""Cue helpers and exporters (SRT / VTT / TXT / DOCX / JSON)."""
import json
import os
import re

from .i18n import tr

PUNCT = "，。；：！？、,.;:!?"


def fmt_ts(t: float, sep: str = ",") -> str:
    t = max(0.0, float(t or 0))
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = int(t % 60)
    ms = int(round((t - int(t)) * 1000))
    if ms == 1000:
        s += 1
        ms = 0
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def parse_ts(text: str) -> float:
    text = text.strip().replace(",", ".")
    m = re.match(r"^(\d+):(\d+):(\d+)(?:\.(\d+))?$", text)
    if not m:
        raise ValueError(tr("时间格式错误: {text}", "Invalid time format: {text}", text=text))
    h, mi, s, frac = m.groups()
    return int(h) * 3600 + int(mi) * 60 + int(s) + (int((frac or "0").ljust(3, "0")[:3]) / 1000.0)


def sort_fix(cues: list) -> list:
    cues = sorted(cues, key=lambda c: (float(c["start"]), float(c["end"])))
    for i, c in enumerate(cues):
        if float(c["end"]) <= float(c["start"]):
            c["end"] = float(c["start"]) + 0.6
        if i and float(c["start"]) < float(cues[i - 1]["end"]) - 0.05:
            c["start"] = float(cues[i - 1]["end"])
            if float(c["end"]) <= float(c["start"]):
                c["end"] = float(c["start"]) + 0.6
    return cues


def _cue_lines(cue: dict, bilingual: bool) -> list:
    lines = [str(cue.get("text", "")).strip()]
    if bilingual:
        t2 = str(cue.get("text2", "") or "").strip()
        if t2:
            lines.append(t2)
    return [x for x in lines if x]


def to_srt(cues: list, bilingual: bool = False) -> str:
    out = []
    for i, c in enumerate(sort_fix([dict(c) for c in cues]), 1):
        body = "\n".join(_cue_lines(c, bilingual))
        out.append(f"{i}\r\n{fmt_ts(c['start'])} --> {fmt_ts(c['end'])}\r\n{body}\r\n")
    return "\r\n".join(out)


def to_vtt(cues: list, bilingual: bool = False) -> str:
    parts = ["WEBVTT", ""]
    for c in sort_fix([dict(c) for c in cues]):
        body = "\n".join(_cue_lines(c, bilingual))
        parts.append(f"{fmt_ts(c['start'], '.')} --> {fmt_ts(c['end'], '.')}")
        parts.append(body)
        parts.append("")
    return "\n".join(parts)


def to_txt(cues: list, bilingual: bool = False, with_time: bool = False) -> str:
    rows = []
    for c in sort_fix([dict(c) for c in cues]):
        body = " ".join(_cue_lines(c, bilingual))
        if with_time:
            rows.append(f"[{fmt_ts(c['start'], '.')}] {body}")
        else:
            rows.append(body)
    return "\n".join(rows)


def to_ass(cues: list, style: dict, bilingual: bool = False) -> str:
    """Used only when an advanced burn is requested (kept simple: SRT is the default path)."""
    from .media import _ass_color

    font = style.get("font") or "Microsoft YaHei"
    size = int(style.get("size") or 22)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},{_ass_color(style.get('color') or '#FFFFFF')},&H000000FF,{_ass_color(style.get('outline_color') or '#000000')},&H80000000,{(-1 if style.get('bold') else 0)},0,0,0,100,100,0,0,1,{float(style.get('outline') or 0)},{float(style.get('shadow') or 0)},{int(style.get('alignment') or 2)},20,20,{int(style.get('margin_v') or 36)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    body = []
    for c in sort_fix([dict(c) for c in cues]):
        text = "\\N".join(_cue_lines(c, bilingual)).replace("\n", "\\N")
        body.append(f"Dialogue: 0,{fmt_ts(c['start'], '.')},{fmt_ts(c['end'], '.')},Default,,0,0,0,,{text}")
    return head + "\n".join(body) + "\n"


def to_docx(cues: list, path: str, opts: dict) -> str:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    bilingual = bool(opts.get("bilingual"))
    with_time = bool(opts.get("with_time"))
    font = opts.get("font") or "微软雅黑"
    size = float(opts.get("size") or 12)
    spacing = float(opts.get("line_spacing") or 1.5)
    title = (opts.get("title") or "").strip()

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = font
    style.font.size = Pt(size)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), font)
    pf = style.paragraph_format
    pf.line_spacing = spacing
    pf.space_after = Pt(6)

    if title:
        h = doc.add_paragraph()
        r = h.add_run(title)
        r.bold = True
        r.font.size = Pt(size + 4)
        h.alignment = WD_ALIGN_PARAGRAPH.CENTER

    paragraphs = opts.get("paragraphs")
    if paragraphs:
        # AI 整理的段落稿：一段一行，首行缩进两字，像正常文稿
        indent = float(opts.get("first_line_indent") if opts.get("first_line_indent") is not None else 2)
        for text in paragraphs:
            text = str(text).strip()
            if not text:
                continue
            p = doc.add_paragraph()
            p.paragraph_format.first_line_indent = Pt(size * indent)
            p.paragraph_format.space_after = Pt(8)
            r = p.add_run(text)
            r.font.name = font
            r._element.rPr.rFonts.set(qn("w:eastAsia"), font)
        doc.save(path)
        return path

    for c in sort_fix([dict(c) for c in cues]):
        p = doc.add_paragraph()
        if with_time:
            tr = p.add_run(f"[{fmt_ts(c['start'], '.')} → {fmt_ts(c['end'], '.')}] ")
            tr.font.size = Pt(max(8, size - 3))
            tr.font.color.rgb = RGBColor(0x9A, 0x9A, 0x9A)
            tr.font.name = font
        r = p.add_run(str(c.get("text", "")).strip())
        r.font.name = font
        r._element.rPr.rFonts.set(qn("w:eastAsia"), font)
        if bilingual:
            t2 = str(c.get("text2", "") or "").strip()
            if t2:
                r2 = p.add_run()
                r2.add_break()
                r3 = p.add_run(t2)
                r3.font.name = font
                r3._element.rPr.rFonts.set(qn("w:eastAsia"), font)
                r3.font.color.rgb = RGBColor(0x55, 0x55, 0x55)
    doc.save(path)
    return path


def export(cues: list, path: str, fmt: str, opts: dict | None = None) -> str:
    opts = opts or {}
    fmt = (fmt or "srt").lower()
    bilingual = bool(opts.get("bilingual"))
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    if fmt == "srt":
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            f.write(to_srt(cues, bilingual))
    elif fmt == "vtt":
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(to_vtt(cues, bilingual))
    elif fmt == "txt":
        paragraphs = opts.get("paragraphs")
        if paragraphs:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write("\n\n".join(str(p).strip() for p in paragraphs if str(p).strip()))
            return path
        with open(path, "w", encoding="utf-8", newline="") as f:
            f.write(to_txt(cues, bilingual, bool(opts.get("with_time"))))
    elif fmt == "docx":
        to_docx(cues, path, opts)
    elif fmt == "json":
        with open(path, "w", encoding="utf-8") as f:
            json.dump(sort_fix([dict(c) for c in cues]), f, ensure_ascii=False, indent=2)
    elif fmt == "ass":
        with open(path, "w", encoding="utf-8") as f:
            f.write(to_ass(cues, opts.get("style") or {}, bilingual))
    else:
        raise ValueError(tr("不支持的格式: {fmt}", "Unsupported format: {fmt}", fmt=fmt))
    return path


def split_long(cues: list, max_sec: float = 8.0, max_chars: int = 24) -> list:
    out = []
    for c in sort_fix([dict(c) for c in cues]):
        text = str(c.get("text", ""))
        dur = float(c["end"]) - float(c["start"])
        if dur <= max_sec and len(text) <= max_chars * 1.6:
            out.append(c)
            continue
        parts = _split_text(text, max_chars)
        if len(parts) < 2:
            out.append(c)
            continue
        total = sum(len(p) for p in parts)
        t0 = float(c["start"])
        for i, p in enumerate(parts):
            d = max(1.0, dur * len(p) / total)
            out.append({**c, "start": round(t0, 3), "end": round(min(t0 + d, float(c["end"])), 3), "text": p})
            t0 += d
        out[-1]["end"] = float(c["end"])
    return out


def _split_text(text: str, max_chars: int) -> list:
    parts, cur = [], ""
    for ch in text:
        cur += ch
        if ch in PUNCT and len(cur) >= max(6, max_chars * 0.4):
            parts.append(cur)
            cur = ""
    if cur.strip():
        parts.append(cur)
    if len(parts) < 2:
        return [text]
    return [p.strip() for p in parts if p.strip()]


def stats(cues: list) -> dict:
    if not cues:
        return {"count": 0, "chars": 0, "duration": 0, "avg": 0}
    chars = sum(len(str(c.get("text", ""))) for c in cues)
    dur = sum(max(0.0, float(c["end"]) - float(c["start"])) for c in cues)
    return {
        "count": len(cues),
        "chars": chars,
        "duration": round(dur, 1),
        "avg": round(chars / max(1, len(cues)), 1),
    }


_TIME_RE = r"(\d{1,2}:\d{2}:\d{2}[,.]\d{1,3}|\d{1,2}:\d{2}[,.]\d{1,3})"


def _ass_text(raw: str) -> str:
    """Strip ASS override blocks and turn its escape sequences into plain text."""
    text = re.sub(r"\{[^}]*\}", "", raw or "")
    text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    return text.replace("\\{", "{").replace("\\}", "}").strip()


def parse_ass(text: str) -> list:
    """Parse the [Events] section of an ASS/SSA file."""
    cues = []
    fields = None
    in_events = False
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            in_events = line.lower() == "[events]"
            fields = None
            continue
        if not in_events:
            continue
        if line.lower().startswith("format:"):
            fields = [part.strip().lower() for part in line.split(":", 1)[1].split(",")]
            continue
        if not line.lower().startswith("dialogue:"):
            continue
        payload = line.split(":", 1)[1].lstrip()
        if fields:
            parts = payload.split(",", len(fields) - 1)
            mapping = dict(zip(fields, parts))
        else:
            parts = payload.split(",", 9)
            if len(parts) < 10:
                continue
            mapping = dict(zip(
                ("layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"),
                parts,
            ))
        try:
            start = parse_ts((mapping.get("start") or "").strip())
            end = parse_ts((mapping.get("end") or "").strip())
        except Exception:
            continue
        if end <= start:
            end = start + 0.6
        body = _ass_text(mapping.get("text") or "")
        if not body:
            continue
        if "\n" in body:
            first, rest = body.split("\n", 1)
            cues.append({"start": start, "end": end, "text": first.strip(), "text2": rest.strip()})
        else:
            cues.append({"start": start, "end": end, "text": body})
    return sort_fix(cues)


def parse_subtitle(text: str) -> list:
    """Parse SRT / VTT / ASS / SSA / simple 'time -> time' blocks into cues."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    if re.search(r"(?im)^\s*\[events\]\s*$", text):
        return parse_ass(text)
    cues = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        if lines[0].upper().startswith("WEBVTT") or lines[0].startswith("NOTE"):
            lines = lines[1:]
            if not lines:
                continue
        tline = None
        for i, ln in enumerate(lines[:3]):
            if "-->" in ln:
                tline = i
                break
        if tline is None:
            continue
        parts = lines[tline].split("-->")
        if len(parts) != 2:
            continue
        a = re.sub(r"[^\d:.,]", "", parts[0].strip())
        b = re.sub(r"[^\d:.,]", "", parts[1].strip())
        try:
            start, end = parse_ts(a), parse_ts(b)
        except Exception:
            continue
        body = "\n".join(lines[tline + 1:]).strip()
        body = body.replace("\\N", "\n")
        if not body:
            continue
        if "\n" in body:
            first, rest = body.split("\n", 1)
            cues.append({"start": start, "end": end, "text": first.strip(), "text2": rest.strip()})
        else:
            cues.append({"start": start, "end": end, "text": body})
    return sort_fix(cues)


def load_subtitle_file(path: str) -> list:
    raw = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            with open(path, "r", encoding=enc) as f:
                raw = f.read()
            break
        except UnicodeDecodeError:
            continue
    if raw is None:
        raise RuntimeError(tr("无法识别字幕文件编码", "Could not detect the subtitle file encoding"))
    return parse_subtitle(raw)
