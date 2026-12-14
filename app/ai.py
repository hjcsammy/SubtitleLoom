"""Optional AI helpers on top of any OpenAI-compatible endpoint (polish / translate / punctuate)."""
import json
import re

import requests

SYSTEM_POLISH = (
    "你是专业的中文/英文语音转写字幕校对员。用户会给你若干条带编号的字幕文本，"
    "这些文本来自自动语音识别，可能包含同音错字、专有名词错误、数字错误或缺失标点。"
    "请逐条修正，要求：1) 保持原意与信息量，不要增删内容；2) 数字、单位、专有名词要符合上下文；"
    "3) 中文使用全角标点；4) 不改变条目数量与编号；5) 只输出 JSON 数组，"
    "形如 [{\"i\":1,\"text\":\"修正后的文本\"}]，不要输出任何解释。"
)

SYSTEM_TRANSLATE = (
    "你是专业字幕翻译。用户会给你若干条带编号的字幕原文，请翻译成目标语言，"
    "要求：1) 口语化、简洁，适合字幕阅读；2) 保留数字与专有名词；3) 不合并、不拆分条目；"
    "4) 只输出 JSON 数组，形如 [{\"i\":1,\"text\":\"译文\"}]，不要输出任何解释。"
)


class AIError(RuntimeError):
    pass


def _endpoint(cfg: dict) -> str:
    base = (cfg.get("base_url") or "").strip().rstrip("/")
    if not base:
        raise AIError("未配置 AI 接口地址（设置 → AI）")
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return base + "/chat/completions"
    if base.endswith("/openai"):
        return base + "/v1/chat/completions"
    return base + "/v1/chat/completions"


def chat(cfg: dict, messages: list, temperature: float | None = None, max_tokens: int = 4096) -> str:
    key = (cfg.get("api_key") or "").strip()
    if not key:
        raise AIError("未配置 API Key（设置 → AI）")
    payload = {
        "model": cfg.get("model") or "deepseek-chat",
        "messages": messages,
        "temperature": float(cfg.get("temperature", 0.2) if temperature is None else temperature),
        "max_tokens": max_tokens,
        "stream": False,
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    try:
        r = requests.post(_endpoint(cfg), json=payload, headers=headers, timeout=180)
    except requests.RequestException as e:
        raise AIError(f"请求失败: {e}")
    if r.status_code == 401:
        raise AIError("鉴权失败（401）：请检查 API Key")
    if r.status_code == 404:
        raise AIError(f"接口不存在（404）：{_endpoint(cfg)}")
    if r.status_code >= 400:
        raise AIError(f"接口返回 {r.status_code}: {r.text[:500]}")
    try:
        data = r.json()
        return data["choices"][0]["message"]["content"]
    except Exception:
        raise AIError(f"返回格式异常: {r.text[:500]}")


def _parse_items(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    m = re.search(r"\[.*\]", text, re.S)
    if not m:
        raise AIError(f"无法解析 AI 返回: {text[:200]}")
    try:
        items = json.loads(m.group(0))
    except Exception:
        raise AIError(f"无法解析 AI 返回: {text[:200]}")
    out = {}
    for it in items:
        try:
            out[int(it["i"])] = str(it["text"]).strip()
        except Exception:
            continue
    return out


def process(cues: list, cfg: dict, mode: str = "polish", target_lang: str = "English",
            start_index: int = 0, end_index: int | None = None, progress=None) -> dict:
    """Returns {index: new_text}. Index is 0-based into `cues`."""
    batch = max(5, int(cfg.get("batch_size") or 40))
    end_index = len(cues) if end_index is None else min(end_index, len(cues))
    subset = list(range(max(0, start_index), end_index))
    system = SYSTEM_TRANSLATE if mode == "translate" else SYSTEM_POLISH
    result = {}
    total = len(subset) or 1
    for n, base in enumerate(range(0, len(subset), batch), 1):
        idxs = subset[base:base + batch]
        lines = []
        for i in idxs:
            lines.append(f"{i + 1}. {str(cues[i].get('text', '')).strip()}")
        user = "\n".join(lines)
        if mode == "translate":
            user = f"目标语言: {target_lang}\n" + user
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        last_err = None
        for attempt in range(3):
            try:
                raw = chat(cfg, messages)
                items = _parse_items(raw)
                if not items:
                    raise AIError("AI 未返回有效条目")
                for i in idxs:
                    if (i + 1) in items:
                        result[i] = items[i + 1]
                break
            except AIError as e:
                last_err = e
                messages = messages + [
                    {"role": "assistant", "content": raw if "raw" in dir() else ""},
                    {"role": "user", "content": "只输出 JSON 数组，不要解释。"},
                ]
        else:
            raise last_err or AIError("AI 处理失败")
        if progress:
            progress(n / max(1, (len(subset) + batch - 1) // batch), len(result), total)
    return result


def test(cfg: dict) -> str:
    return chat(cfg, [{"role": "user", "content": "回复：ok"}], temperature=0, max_tokens=16)
