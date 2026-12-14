# 字幕工坊 · SubtitleStudio

把视频/音频变成字幕，在软件里边看边改，再导出 SRT / Word 或直接把字幕烧进视频。全程本地运行，不联网也能识别。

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
│  ├─ paths.py           运行路径（源码 / 打包两种形态）
│  └─ static/            index.html · app.js · style.css
├─ tools/
│  ├─ make_icon.py       生成 app.ico / favicon.png
│  └─ smoke.py           HTTP API 冒烟测试
├─ vendor/               ffmpeg.exe · ffprobe.exe（构建时拷入）
├─ models/<id>/          faster-whisper 模型（model.bin 等）
├─ run.py                PyInstaller 入口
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
- **模型下载**：2MB 分块 + 多连接 + 断点续传 + 停滞 120 秒自动换源（HF ↔ ModelScope）。

## 已知限制

- 首次启动 10~20 秒（WebView2 初始化 + 引擎拉起）。
- Windows 窗口/WebView2 相关代码只测过 Windows 10/11。
- AI 校对/翻译需要自备 OpenAI 兼容接口，Key 存在本机 `data/settings.json`。
