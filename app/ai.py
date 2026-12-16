"""Optional AI helpers on top of any OpenAI-compatible endpoint (polish / translate / punctuate)."""
import json
import re

import requests

from .i18n import tr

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

SYSTEM_COMPOSE = (
    "你是专业的中文会议记录整理员。用户会按时间顺序给你一段自动语音识别的字幕文本，"
    "请把它整理成一份连贯的书面稿：1) 去掉口头语、语气词、结巴重复和识别噪声；"
    "2) 补全标点，按意思合并成自然段（每段 3~6 句），不要逐条罗列、不要编号、不要加小标题；"
    "3) 严格保留原意、数字、单位、专有名词，不要编造、不要引申、不要总结出原文没有的结论；"
    "4) 只输出正文，段落之间空一行；5) 开头如果是接着上一段没说完的话，把它接完整，不要重复已经说过的内容。"
)


class AIError(RuntimeError):
    pass


class AITruncated(AIError):
    """Output hit the token cap (reasoning models can burn it all before writing anything)."""


def _system_prompt(mode: str, context: str) -> str:
    """把用户填的提示词当背景喂给模型，让它按上下文改同音字（但不许抄进结果）。"""
    base = SYSTEM_TRANSLATE if mode == "translate" else SYSTEM_POLISH
    ctx = (context or "").strip()
    if mode == "translate" or not ctx:
        return base
    return (
        base
        + "\n背景资料（只用来判断同音字，绝对不要把这些内容写进结果）：" + ctx
        + "\n补充规则：6) 人名、地名、机构名等专有名词按常见写法修正；"
        "7) 原文里的英文缩写（如 HTTP、JSON、SDK）保持原样不要替换；"
        "8) 没把握就别改，宁可漏改也不要改错。"
    )


def _root(cfg: dict) -> str:
    base = (cfg.get("base_url") or "").strip().rstrip("/")
    if not base:
        raise AIError(tr("未配置 AI 接口地址（设置 → AI 接口）",
                         "No AI endpoint URL configured (Settings → AI API)"))
    return base


def _endpoint(cfg: dict) -> str:
    """Chat URL; accepts a base, .../v1, or the full .../chat/completions."""
    base = _root(cfg)
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return base + "/chat/completions"
    if base.endswith("/openai"):
        return base + "/v1/chat/completions"
    return base + "/v1/chat/completions"


def models_url(cfg: dict) -> str:
    """GET /models next to the chat endpoint (OpenAI-compatible servers expose it)."""
    ep = _endpoint(cfg)
    if ep.endswith("/chat/completions"):
        return ep[: -len("/chat/completions")] + "/models"
    return _root(cfg) + "/v1/models"


def _server_detail(r) -> str:
    try:
        data = r.json()
    except Exception:
        return (r.text or "").strip().replace("\n", " ")[:300]
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict):
        return str(err.get("message") or err)[:300]
    if isinstance(err, str):
        return err[:300]
    return str(data)[:300]


_HTTP_HINT = {
    400: ("请求被拒绝（400）：多半是模型名不在这个接口的可用列表里",
          "Request rejected (400): the model name is probably not offered by this endpoint"),
    401: ("鉴权失败（401）：API Key 无效或过期", "Authentication failed (401): the API key is invalid or expired"),
    402: ("余额不足（402）：去服务商后台充值", "Insufficient balance (402): top up in the provider's dashboard"),
    403: ("没有权限（403）：检查 Key 的权限 / 实名状态",
          "Permission denied (403): check the key's permissions and verification status"),
    404: ("接口不存在（404）：base_url 可能填错了", "Endpoint not found (404): base_url may be wrong"),
    429: ("请求太频繁（429）：稍等重试，或把批量调小",
          "Too many requests (429): wait and retry, or lower the batch size"),
}


def _http_error(r, url: str) -> AIError:
    hint = tr(*_HTTP_HINT[r.status_code]) if r.status_code in _HTTP_HINT else tr(
        "接口返回 {status}", "Endpoint returned {status}", status=r.status_code)
    detail = _server_detail(r)
    if r.status_code == 401:
        if "bearer sk-" in detail.lower():
            hint = tr("接口只接受 sk- 开头的密钥（Authorization: Bearer sk-…），当前值格式不对",
                      "This endpoint only accepts keys starting with sk- (Authorization: Bearer sk-…); the current value is invalid")
        else:
            hint += tr("。提示：控制台里显示的 UUID 往往只是 Key ID，真正的密钥形如 sk-xxxxxxxx",
                       ". Tip: a UUID shown in the dashboard is often just the key ID; the actual key looks like sk-xxxxxxxx")
    msg = hint + "\n" + tr("地址：{url}", "URL: {url}", url=url)
    if detail:
        msg += "\n" + tr("服务端返回：{detail}", "Server response: {detail}", detail=detail)
    return AIError(msg)


def chat(cfg: dict, messages: list, temperature: float | None = None, max_tokens: int = 4096,
         retry_smaller: bool = True) -> str:
    key = (cfg.get("api_key") or "").strip()
    if not key:
        raise AIError(tr("未配置 API Key（设置 → AI 接口）",
                         "No API key configured (Settings → AI API)"))
    payload = {
        "model": cfg.get("model") or "deepseek-chat",
        "messages": messages,
        "temperature": float(cfg.get("temperature", 0.2) if temperature is None else temperature),
        "max_tokens": max_tokens,
        "stream": False,
    }
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    url = _endpoint(cfg)
    try:
        r = requests.post(url, json=payload, headers=headers, timeout=180)
    except requests.exceptions.SSLError as e:
        raise AIError(tr("证书校验失败，地址可能不对或代理有中间人证书\n地址：{url}\n{err}",
                         "Certificate verification failed; the URL may be wrong or a proxy may be intercepting TLS\nURL: {url}\n{err}",
                         url=url, err=e))
    except requests.exceptions.Timeout:
        raise AIError(tr("请求超时（180 秒）：{url}", "Request timed out (180 s): {url}", url=url))
    except requests.exceptions.ConnectionError as e:
        raise AIError(tr("连不上接口，检查地址、网络或代理\n地址：{url}\n{err}",
                         "Cannot reach the endpoint; check the URL, network or proxy\nURL: {url}\n{err}",
                         url=url, err=e))
    except requests.RequestException as e:
        raise AIError(tr("请求失败：{err}\n地址：{url}", "Request failed: {err}\nURL: {url}",
                         err=e, url=url))
    if r.status_code >= 400:
        detail = _server_detail(r)
        # 有的服务商把 max_tokens 上限压得很低，自动退回 4096 再试一次
        if retry_smaller and r.status_code == 400 and "max_tokens" in detail.lower() and max_tokens > 4096:
            return chat(cfg, messages, temperature, 4096, retry_smaller=False)
        raise AIError(_http_error(r, url))
    try:
        data = r.json()
        choice = data["choices"][0]
        message = choice.get("message") or {}
        content = message.get("content") or ""
    except Exception:
        raise AIError(tr("返回格式异常（不是 OpenAI 兼容的 chat/completions 响应）\n地址：{url}\n{body}",
                         "Unexpected response format (not an OpenAI-compatible chat/completions response)\nURL: {url}\n{body}",
                         url=url, body=r.text[:300]))
    if choice.get("finish_reason") == "length":
        raise AITruncated(
            tr("输出被 token 上限截断（max_tokens={max_tokens}）。推理模型会先花 token 思考"
               "（本次推理 {reasoning}），所以要给它更小的批次或更大的上限",
               "Output hit the token cap (max_tokens={max_tokens}). Reasoning models spend tokens thinking first "
               "(this run used {reasoning}), so use a smaller batch or a larger limit",
               max_tokens=max_tokens,
               reasoning=((data.get('usage') or {}).get('completion_tokens_details') or {}).get('reasoning_tokens'))
        )
    if not content.strip():
        raise AITruncated(tr("模型没有输出正文（可能全用在推理上了，max_tokens={max_tokens}）",
                             "The model produced no content (it may have spent its budget reasoning, max_tokens={max_tokens})",
                             max_tokens=max_tokens))
    return content


def list_models(cfg: dict) -> list:
    """Ask the endpoint for its model ids (GET /models); most compatible servers support it."""
    key = (cfg.get("api_key") or "").strip()
    if not key:
        raise AIError(tr("未配置 API Key（设置 → AI 接口）",
                         "No API key configured (Settings → AI API)"))
    url = models_url(cfg)
    try:
        r = requests.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=30)
    except requests.exceptions.Timeout:
        raise AIError(tr("获取模型超时（30 秒）：{url}", "Timed out fetching models (30 s): {url}", url=url))
    except requests.RequestException as e:
        raise AIError(tr("连不上接口，检查地址、网络或代理\n地址：{url}\n{err}",
                         "Cannot reach the endpoint; check the URL, network or proxy\nURL: {url}\n{err}",
                         url=url, err=e))
    if r.status_code >= 400:
        raise AIError(_http_error(r, url))
    try:
        data = r.json()
    except Exception:
        raise AIError(tr("返回的不是 JSON\n地址：{url}\n{body}", "Response is not JSON\nURL: {url}\n{body}",
                         url=url, body=r.text[:300]))
    items = data.get("data") or data.get("models") or []
    ids = []
    for it in items:
        if isinstance(it, str):
            ids.append(it)
        elif isinstance(it, dict):
            mid = it.get("id") or it.get("name") or it.get("model")
            if mid:
                ids.append(str(mid))
    ids = sorted(dict.fromkeys(ids))
    if not ids:
        raise AIError(tr("接口没有返回模型列表（可能不支持 /models）\n地址：{url}",
                         "The endpoint returned no model list (it may not support /models)\nURL: {url}", url=url))
    return ids


_ITEM_RE = re.compile(r'\{\s*"i"\s*:\s*(\d+)\s*,\s*"text"\s*:\s*("(?:[^"\\]|\\.)*")\s*\}', re.S)


def _parse_items(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    items = None
    m = re.search(r"\[.*\]", text, re.S)
    if m:
        try:
            items = json.loads(m.group(0))
        except Exception:
            items = None
    if not isinstance(items, list):
        # 容错解析：数组被截断（推理模型常干的事）或模型没按数组输出，
        # 就把已经完整的 {"i":N,"text":"..."} 一条条抠出来，能救多少算多少
        items = []
        for mt in _ITEM_RE.finditer(text):
            try:
                items.append({"i": int(mt.group(1)), "text": json.loads(mt.group(2))})
            except Exception:
                continue
        if not items:
            raise AIError(tr("无法解析 AI 返回: {text}", "Could not parse the AI response: {text}",
                             text=text[:300]))
    out = {}
    for it in items:
        try:
            out[int(it["i"])] = str(it["text"]).strip()
        except Exception:
            continue
    return out


def _token_budget(n: int) -> int:
    """推理模型每条字幕大约花 130 个推理 token，再加正文；给足预算，但别超过常见上限。"""
    return max(4096, min(8192, 1500 + 200 * max(1, n)))


def process(cues: list, cfg: dict, mode: str = "polish", target_lang: str = "English",
            start_index: int = 0, end_index: int | None = None, progress=None, on_warn=None,
            context: str = "") -> dict:
    """Returns {index: new_text}. Index is 0-based into `cues`."""
    per_batch = max(1, min(30, int(cfg.get("batch_size") or 20)))
    max_chars = 1200
    end_index = len(cues) if end_index is None else min(end_index, len(cues))
    subset = list(range(max(0, start_index), end_index))
    system = _system_prompt(mode, context)
    result = {}

    # 按条数 + 字符数切块：批次太大时推理模型会把输出预算耗在思考上
    chunks: list[list[int]] = []
    cur: list[int] = []
    size = 0
    for i in subset:
        t = str(cues[i].get("text", ""))
        if cur and (len(cur) >= per_batch or size + len(t) > max_chars):
            chunks.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(t) + 8
    if cur:
        chunks.append(cur)

    def run(idxs: list[int]):
        if not idxs:
            return
        lines = [f"{i + 1}. {str(cues[i].get('text', '')).strip()}" for i in idxs]
        user = "\n".join(lines)
        if mode == "translate":
            user = f"目标语言: {target_lang}\n" + user
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        last_err = None
        for attempt in range(2):
            try:
                raw = chat(cfg, messages, max_tokens=_token_budget(len(idxs)))
            except AITruncated as e:
                last_err = e
                break                      # 预算不够，重试同样的请求没用，直接拆半
            except AIError:
                raise                      # 鉴权 / 网络 / 地址错：立刻失败，别刷三次
            try:
                items = _parse_items(raw)
                if not items:
                    raise AIError(tr("AI 未返回有效条目", "AI returned no valid items"))
            except AIError as e:
                last_err = e
                if attempt >= 1:
                    break
                messages = messages + [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": "只输出 JSON 数组，不要任何解释。"},
                ]
                continue
            for i in idxs:
                if (i + 1) in items:
                    result[i] = items[i + 1]
            return
        # 整块失败：拆成两半重来；只剩一条还失败，就记一条警告，不拖垮整个任务
        if len(idxs) > 1:
            mid = len(idxs) // 2
            run(idxs[:mid])
            run(idxs[mid:])
        elif on_warn:
            on_warn(tr("第 {n} 条处理失败：{err}", "Item {n} failed: {err}",
                       n=idxs[0] + 1, err=last_err))

    for n, chunk in enumerate(chunks, 1):
        run(chunk)
        if progress:
            progress(n / max(1, len(chunks)), len(result), len(subset))
    return result


_LEAD_JUNK = re.compile(r"^[^\n]{0,12}(?:好的|以下是|下面是|整理如下|整理后)[^\n]{0,40}[：:]\s*")
_PARA_PREFIX = re.compile(r"^\s*(?:第[一二三四五六七八九十\d]+[段部分节]|[（(]?\d+[)）.、]|[-*•])\s*")
_END_PUNCT = "。！？…；：.!?;:”」』）)"


def _split_paragraphs(text: str) -> list[str]:
    """把模型返回的正文切成段落，顺手去掉"好的，以下是整理后的稿子：""第一段："这类前缀。"""
    text = (text or "").strip()
    text = re.sub(r"^```[a-zA-Z]*|```$", "", text, flags=re.M).strip()
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    if not blocks:
        return []
    out = []
    for b in blocks:
        b = _LEAD_JUNK.sub("", b)
        b = _PARA_PREFIX.sub("", b)
        b = re.sub(r"[ \t]*\n[ \t]*", "", b).strip()
        if b:
            out.append(b)
    return out


def _merge_paragraphs(paras: list[str]) -> list[str]:
    """批与批之间可能把一句话切在两段，接着补上。"""
    merged: list[str] = []
    for p in paras:
        if merged and merged[-1] and merged[-1][-1] not in _END_PUNCT:
            merged[-1] += p
        else:
            merged.append(p)
    return merged


def _compose_budget(chars: int) -> int:
    return max(4096, min(8192, 2000 + chars))


def compose(cues: list, cfg: dict, start_index: int = 0, end_index: int | None = None,
            progress=None, on_warn=None, context: str = "") -> list:
    """把逐条字幕整理成段落稿（书面语、去口头语、按语义分段）。返回段落列表。"""
    per = max(4, min(40, int(cfg.get("batch_size") or 20)))
    max_chars = 900
    end_index = len(cues) if end_index is None else min(end_index, len(cues))
    subset = list(range(max(0, start_index), end_index))
    system = SYSTEM_COMPOSE
    ctx = (context or "").strip()
    if ctx:
        system += "\n背景资料（只用来判断同音字和术语，不要把这些内容写进稿子）：" + ctx

    chunks: list[list[int]] = []
    cur: list[int] = []
    size = 0
    for i in subset:
        t = str(cues[i].get("text", ""))
        if cur and (len(cur) >= per or size + len(t) > max_chars):
            chunks.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += len(t) + 1
    if cur:
        chunks.append(cur)

    paragraphs: list[str] = []

    def run(idxs: list[int]):
        if not idxs:
            return
        user = "".join(str(cues[i].get("text", "")).strip() for i in idxs)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        last_err = None
        for attempt in range(2):
            try:
                raw = chat(cfg, messages, max_tokens=_compose_budget(len(user)))
            except AITruncated as e:
                last_err = e
                break                      # 额度不够，拆半重来
            except AIError:
                raise
            if raw.strip():
                paragraphs.extend(_split_paragraphs(raw))
                return
            last_err = AIError(tr("AI 返回了空内容", "AI returned empty content"))
        if len(idxs) > 1:
            mid = len(idxs) // 2
            run(idxs[:mid])
            run(idxs[mid:])
        elif on_warn:
            on_warn(tr("第 {n} 条附近整理失败：{err}", "Composing failed near item {n}: {err}",
                       n=idxs[0] + 1, err=last_err))

    for n, chunk in enumerate(chunks, 1):
        run(chunk)
        if progress:
            progress(n / max(1, len(chunks)), len(paragraphs), len(chunks))
    return _merge_paragraphs(paragraphs)


def test(cfg: dict) -> str:
    # 推理模型光想一句 "ok" 也要上百 token，16 个 token 会直接把预算用光
    return chat(cfg, [{"role": "user", "content": "回复：ok"}], temperature=0, max_tokens=512)
