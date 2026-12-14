# 字幕工坊 · SubtitleStudio

把视频/音频变成字幕，在软件里边看边改，再导出 SRT / Word 或直接把字幕烧进视频。全程本地运行，不联网也能识别。

> 作者 [hjcsammy](https://github.com/hjcsammy) · 许可 MIT · 界面支持中文 / English，外观跟随系统深浅色

![深色界面](docs/screenshot-dark.png)

<sub>浅色 / English 主题见 [docs/screenshot-light.png](docs/screenshot-light.png)</sub>

**English** · Turn videos into subtitles locally: faster-whisper (CTranslate2) on CPU/GPU, ffmpeg for audio/ burn-in,
edit in the built-in player, export SRT/VTT/TXT/DOCX, optional AI proofreading/paragraph drafting via any
OpenAI-compatible endpoint. UI available in Chinese and English; theme follows the system. MIT licensed.

## 下载

[Releases](https://github.com/hjcsammy/SubtitleStudio/releases) 提供打包好的 Windows 便携版
（解压即用，不含模型；首次运行在应用内下载一个模型即可离线使用）。

- 桌面端：`SubtitleStudio.exe`（PyInstaller 打包，自带 WebView2 窗口）
- 界面：Flask + 原生 HTML/JS（无前端框架，改起来简单）
- 识别：faster-whisper / CTranslate2（CPU int8，有 CUDA 时自动尝试 GPU）
- 音视频：ffmpeg（抽音轨、截帧、烧字幕、封装字幕轨）
- 文档：python-docx（一条字幕一个段落）

## 目录结构

```
SubtitleStudio/
├─ app/
│  ├─ main.py            入口：单实例、拉起引擎进程、开窗口
│  ├─ server.py          Flask API（SSE 任务流、导出、烧录、AI）
│  ├─ asr.py             faster-whisper 封装（模型缓存、流式分段、文本规范化）
│  ├─ media.py           ffmpeg/ffprobe 封装（探测、抽音轨、缩略图、烧录）
│  ├─ subtitles.py       字幕解析/导出（SRT/VTT/TXT/DOCX/JSON/ASS）
│  ├─ models_registry.py 模型目录 + 断点续传下载（ModelScope / HuggingFace 自动切换）
│  ├─ ai.py              OpenAI 兼容接口：校对润色 / 翻译
│  ├─ config.py          设置持久化（data/settings.json）
│  ├─ i18n.py            界面文案下发（locales/*.json → /api/text）
│  ├─ glossary.py        纠错词表（错误=>正确）
│  ├─ info.py            版本 / 作者 / GitHub / 许可证
│  ├─ paths.py           运行路径（源码 / 打包两种形态）
│  └─ static/            index.html · app.js · i18n.js · theme.js · style.css
├─ app/locales/          界面文案：zh-Hans.json · en.json（加语言只加文件）
├─ tools/
│  ├─ make_icon.py       生成 app.ico / favicon.png
│  └─ smoke.py           HTTP API 冒烟测试
├─ vendor/               ffmpeg.exe · ffprobe.exe（构建时拷入）
├─ models/<id>/          faster-whisper 模型（model.bin 等）
├─ run.py                PyInstaller 入口
├─ dev.cmd               源码快速启动（免打包，自动建 venv）
├─ subtitle_studio.spec  打包配置
├─ build.ps1             一键构建 dist/SubtitleStudio
└─ README.txt            给最终用户看的说明（随包分发）
```

## 开发运行

```powershell
# 1) 虚拟环境
python -m venv .venv
.venv\Scripts\python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple `
    flask faster-whisper python-docx pywebview pyinstaller requests pillow waitress

# 2) ffmpeg 放到 vendor/
copy <ffmpeg-bin>\ffmpeg.exe vendor\
copy <ffmpeg-bin>\ffprobe.exe vendor\

# 3) 启动（桌面窗口）
.venv\Scripts\python run.py

# 或浏览器模式 / 只跑服务
.venv\Scripts\python run.py --browser
.venv\Scripts\python run.py --engine --port 8765
```

嫌敲命令麻烦就双击 `dev.cmd`：第一次会自动建 `.venv` 并装依赖，之后直接以源码方式启动；
参数原样透传给 `run.py`，可以拖视频到它上面，或用命令行指定：

```powershell
.\dev.cmd                          # 桌面窗口（另开一个控制台显示日志）
.\dev.cmd --browser                # 用默认浏览器打开
.\dev.cmd --engine --port 8765     # 只跑 HTTP 服务，配合 tools\smoke.py
.\dev.cmd "D:\video.mp4"           # 启动并直接打开这个视频
```

模型：界面「模型」页下载（默认写进 `models/<id>/`）。也可以在代码里调用
`models_registry.download("medium", progress_cb)`。

## 打包

```powershell
.\build.ps1                 # 生成 dist\SubtitleStudio（含 models）
.\build.ps1 -SkipModels     # 不复制模型
```

产物是便携目录：`SubtitleStudio.exe + _internal + models + README.txt`，可整体拷贝运行。
`data/` 在首次运行时自动生成（设置、日志、临时文件）。

## HTTP API（供界面调用，也可外部集成）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/state` | 设置、模型列表、ffmpeg 状态、CUDA 探测 |
| POST | `/api/config` | 保存设置 |
| POST | `/api/probe` | ffprobe 媒体信息 |
| GET | `/api/media?path=` | 视频流（支持 Range，供 `<video>` 播放） |
| GET | `/api/thumb?path=&t=&w=` | 指定时刻缩略图 |
| POST | `/api/jobs/transcribe` | 开始识别 → 返回 job id |
| POST | `/api/jobs/retranscribe` | 重识别某一片段（带前后文提示词） |
| POST | `/api/jobs/burn` | 烧录 / 封装字幕轨 |
| POST | `/api/jobs/model` | 下载模型 |
| POST | `/api/jobs/ai` | AI 校对 / 翻译 |
| POST | `/api/jobs/compose` | 把逐条字幕整理成段落稿（导出 Word/TXT 的「AI 段落稿」用） |
| POST | `/api/ai/test` | 测 AI 接口连通性（返回模型回复，出错带地址和服务端原文） |
| POST | `/api/ai/models` | 拉取接口 `/models` 的模型列表（设置里的「获取模型」用） |
| GET | `/api/text?lang=` | 界面文案包（`{language, languages, strings}`，前端按 key 填 `data-i18n`） |
| GET | `/api/jobs/<id>/stream` | SSE：`progress` / `segment` / `log` / `done` / `error` |
| POST | `/api/jobs/<id>/cancel` | 取消任务 |
| POST | `/api/export` | 导出 srt / vtt / txt / docx / json |
| POST | `/api/import` | 导入现成 SRT/VTT/ASS/TXT |
| POST | `/api/project/save` · GET `/api/project/load` | 工程文件（视频同名 `.ssub.json`） |

## 实现要点

- **UI 与识别彻底分进程**：窗口进程只跑 WebView2；`--engine` 子进程跑 HTTP 服务。
  这是为了绕开 pythonnet/WebView2 在消息循环期间占着 GIL 导致服务线程卡死的问题。
- **服务用 waitress** 而不是 Flask 开发服务器：长连接（SSE）+ 视频 Range 请求更稳。
- **任务模型**：每个长任务一个线程 + 队列，SSE 逐条推送，支持取消。
- **自动分段**：识别后按标点把 8 秒以上的整段拆成多句（可在设置里关掉）。
- **术语纠错**：`初始提示词` 里写背景信息能明显压同音错字；`纠错词表`（每行 `错误=>正确`）
  在识别后和 AI 润色后各替换一遍，用来钉死专有名词、固定写法。
- **AI 兼容推理模型**：按条数 + 字符数切块，`max_tokens` 随批次放大（推理模型的思考也占输出额度）；
  遇到 `finish_reason=length` 会把批次拆半重试，返回的 JSON 被截断时也能把完整的条目救回来。
- **界面文案（i18n）**：`app/locales/<code>.json` 是唯一来源（点号 key + `@name`/`@short`），
  后端 `/api/text` 下发，前端只用 `t('key')` 和 `data-i18n` 占位——HTML 里没有硬编码中文。
  加语言 = 复制一份 JSON 改 `@name`，其余不用动；缺词条会回退到简体中文。
- **主题**：`theme.js` 管 `data-theme`（`system` / `dark` / `light`），存 localStorage；
  `index.html` 首帧前有内联脚本先上色，避免闪一下；系统配色变化时自动跟随。
- **模型下载**：2MB 分块 + 多连接 + 断点续传 + 停滞 120 秒自动换源；源顺序 hf-mirror → ModelScope → HF
  直连（国内直连 HF 实测 0.35 MB/s，镜像 2 MB/s 以上）。

## 已知限制

- 首次启动约 1~3 秒（WebView2 冷启动 + 引擎拉起），之后通常 1~2 秒。
- Windows 窗口/WebView2 相关代码只测过 Windows 10/11。
- AI 校对/翻译需要自备 OpenAI 兼容接口，Key 存在本机 `data/settings.json`。
  设置里「测试连接」会显示**真正请求的 URL 和服务端原始报错**，「获取模型」能列出接口可用的模型名，
  配置错了先看这两处（401 = Key 无效，404 = base_url 不对，400 = 模型名不对）。

## 发布前自检

- **别提交本地数据**：`data/`（含 `settings.json` 里的 AI Key）、`models/`、`vendor/*.exe` 都已在 `.gitignore` 里，
  提交前用 `git status` 确认它们没出现；`settings.json` 不要在任何提交里出现过。
- **版本号**只在 [app/info.py](app/info.py) 改（界面「关于」和 `/api/health` 都读它），打包说明 `README.txt` 同步。
- **个人路径**：`tools/smoke.py` 用 `--video` 传参，`build.ps1` 自动找 Python，不需要改本机路径。
- **回归**：`python tools/smoke.py --video 某视频.mp4` 跑一遍接口，再手动过一遍识别 → AI 润色 → 导出 Word → 合成视频。
- **许可**：MIT，见 [LICENSE](LICENSE)；第三方依赖及其许可见下方。

## 第三方组件

| 组件 | 用途 | 许可 |
|---|---|---|
| faster-whisper / CTranslate2 | 语音识别推理 | MIT / MIT |
| Whisper 模型权重 | 识别模型 | MIT |
| FFmpeg（vendor 内） | 抽音轨 / 烧字幕 / 截帧 | LGPL/GPL（分发时请附带其许可与源码获取方式） |
| Flask · waitress · python-docx · pywebview | 服务与界面 | BSD / ZPL / MIT / BSD |
