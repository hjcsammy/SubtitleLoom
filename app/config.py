"""Persistent settings (portable: data/settings.json next to the exe)."""
import json
import os
import threading

from . import paths

DEFAULTS = {
    "language": "zh",
    "model": "large-v3",
    "compute_type": "int8",
    "device": "auto",           # auto / cpu / cuda
    "cpu_threads": 0,          # 0 -> auto
    "beam_size": 5,
    "auto_split": True,
    "auto_split_sec": 8.0,
    "vad": True,
    "condition_on_previous_text": True,
    # 留空即可；填一段视频里的背景信息/专有名词能显著减少同音错字（示例见 README）
    "initial_prompt": "",
    "glossary": "",             # 纠错词表，每行 错误=>正确，识别后自动替换
    "output_dir": "",           # default: next to the video
    "burn": {
        "font": "Microsoft YaHei",
        "size": 22,
        "color": "#FFFFFF",
        "outline_color": "#000000",
        "outline": 2,
        "shadow": 0,
        "margin_v": 36,
        "alignment": 2,
        "bold": False,
        "crf": 20,
        "preset": "veryfast",
        "encoder": "auto",     # auto / cpu / nvenc / qsv / amf
        "soft": False,
    },
    "docx": {
        "title": "",
        "font": "微软雅黑",
        "size": 12,
        "with_time": False,
        "bilingual": False,
        "line_spacing": 1.5,
    },
    "ai": {
        "base_url": "https://api.deepseek.com/v1",
        "api_key": "",
        "model": "deepseek-chat",
        "temperature": 0.2,
        "batch_size": 20,     # 推理模型要给思考留 token，批次别开太大
    },
    "ui": {
        "last_video": "",
        "recent": [],
        "autosave": True,
        "font_scale": 1.0,
    },
}

_lock = threading.Lock()

def _merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict:
    with _lock:
        if os.path.isfile(paths.CONFIG_PATH):
            try:
                with open(paths.CONFIG_PATH, "r", encoding="utf-8") as f:
                    cfg = _merge(DEFAULTS, json.load(f))
                return cfg
            except Exception:
                pass
        return json.loads(json.dumps(DEFAULTS))


def save(cfg: dict) -> dict:
    with _lock:
        merged = _merge(DEFAULTS, cfg or {})
        tmp = paths.CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
        os.replace(tmp, paths.CONFIG_PATH)
        return merged
