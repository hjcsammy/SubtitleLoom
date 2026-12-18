<div align="center">

<img src="docs/app-icon.png" width="110" alt="SubtitleLoom">

<h1>SubtitleLoom</h1>

<p><strong>本地把视频变成字幕：边看边改，导出成片</strong></p>

<p>
  <a href="#快速开始">快速开始</a> ·
  <a href="#功能">功能</a> ·
  <a href="#速度参考">速度</a> ·
  <a href="#已知限制">已知限制</a> ·
  <a href="#打包">打包</a> ·
  <a href="#许可">许可</a>
</p>

<p>
  <strong>简体中文</strong> · <a href="README.en.md">English</a>
</p>

<p>
  <a href="https://github.com/hjcsammy/SubtitleLoom/releases/latest">
    <img src="https://img.shields.io/badge/Download-v1.3.0-2ea44f?style=for-the-badge" alt="Download">
  </a>
  <img src="https://img.shields.io/badge/License-MIT-blue?style=for-the-badge" alt="MIT">
  <img src="https://img.shields.io/badge/Platform-Windows%20x64-0078D4?style=for-the-badge" alt="Windows">
</p>

</div>

---

把视频/音频丢进来，用内置播放器边看边改字幕，最后导出 SRT / VTT / TXT / Word，或者直接把字幕烧进画面。
识别用 [faster-whisper](https://github.com/SYSTRAN/faster-whisper) / CTranslate2 **全程本地运行**，
断网也能用；音视频处理用内置的 ffmpeg，不依赖系统环境。

![界面](docs/screenshot-dark.png)

> [!IMPORTANT]
> **目前只支持 Windows 10/11。** 便携版不带识别模型（每个 0.1~2.9GB，太大），
> 首次运行在应用内下载一个即可，之后完全离线。
>
> 内置 ffmpeg 以 LGPL/GPL 分发，二次分发时请一并保留其许可说明。

## 快速开始

### 只想用

1. **[下载最新版本](https://github.com/hjcsammy/SubtitleLoom/releases/latest)**（约 278 MB 的 zip）
2. 解压到任意目录（便携版，无需安装，也不必装 Python）
3. 双击 **`SubtitleLoom.exe`**
4. 首次运行：右上角「模型」→ 下载一个识别模型（推荐 `large-v3-turbo`，1.6GB；硬盘紧张选 `medium`，1.5GB）
5. 把视频拖进窗口（或点「打开视频」）→ 「开始识别」

解压后的目录长这样：

```
SubtitleLoom\
  SubtitleLoom.exe    <- 双击这个
  README.txt            <- 给最终用户的说明
  _internal\            <- 运行时和依赖，别删
data\                 <- 首次运行自动生成：设置、日志、临时文件、工程历史备份
  models\               <- 模型目录（下载后出现在这里）
```

`data\settings.json` 里存着所有设置**和 AI Key**，分享程序目录前记得清掉。

> [!NOTE]
> Windows 会给「从网上下载的 zip」里解压出的 DLL 打上 *来自网络* 标记，.NET 会拒绝加载这类程序集，
> 表现就是**双击没反应、反而弹出一个浏览器页面**。程序启动时会自动清除这个标记；
> 万一还是退回浏览器，就右键解压目录 → 属性 → 勾选「解除锁定」→ 确定，再运行一次。

### 从源码运行

需要 Python 3.10+：

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple `
    flask faster-whisper python-docx pywebview requests pillow waitress
.\dev.cmd            # 首次会自动建 venv、装依赖，然后以源码方式启动
```

`dev.cmd` 的参数会原样传给 `run.py`：`--browser` 用默认浏览器打开，`--engine --port 8765` 只跑服务，
也可以把视频拖到它上面直接打开。ffmpeg 需要放在 `vendor\`（见 [README.txt](README.txt)）。

## 升级

新版本的 zip 里只有 `SubtitleLoom.exe`、`_internal\` 和 `README.txt`，**不含** `data\` 与 `models\`：

- **从 1.1.x 升级**：旧目录叫 `SubtitleStudio\`。先关闭程序，把旧目录改名为 `SubtitleLoom\`，再把新 zip 解压到它的**上一级目录**，提示覆盖/合并时选「是」；最后删掉里面旧的 `SubtitleStudio.exe`。
  `data\`（设置、AI Key、日志）和 `models\`（已下载的模型）原样保留，不用重新下载、不用重新配。
- **覆盖升级（1.2.0 起）**：先关闭程序，把新 zip 解压到 `SubtitleLoom\` 的上一级目录，提示覆盖/合并时选「是」。
- **装到新目录**：把旧目录的 `data\` 和 `models\` 整个复制过去即可。
- 模型占空间大，只留常用的就行：`models\` 下每个子目录是一个模型，删掉不需要的目录即可。
- 备份只需要 `data\settings.json`——但里面有你自己的 AI Key，别发给别人。

## 功能

### 识别

| 项 | 说明 |
|---|---|
| 模型 | tiny · base · small · medium · large-v3-turbo · large-v3，可在应用内下载/删除 |
| 运行位置 | CPU int8 默认；NVIDIA 显卡可在设置里一键下载 CUDA 运行库，自动使用 GPU（int8_float32，兼容 GTX 10xx），失败自动回退 CPU |
| GPU 运行库 | 检测到 NVIDIA 驱动但缺少 cuBLAS 时，设置 → 识别 可一键下载（约 530MB，占用约 740MB 磁盘） |
| 语言 | 中文 / 英语 / 日语 / 韩语 / 粤语 / 自动检测 |
| 提示词 | 一段背景信息能明显减少同音错字（如“人工智能”被听成“人工只能”） |
| 纠错词表 | 每行 `错误=>正确`，识别后和 AI 润色后各替换一遍，钉死专有名词、固定写法 |
| 自动化 | 按标点把 8 秒以上的整段拆成多句 |

### 边看边改

- **波形时间轴**：点击定位，拖动字幕块移动或拖动两端改时间，滚轮缩放 / 拖动空白平移 / 「适应」显示全片
- **字幕质检**：过短 / 语速快 / 单行过长 / 前后重叠 / 缺译文 / 低置信度，可逐条定位，一键修复重叠和过短
- 双语字幕的原文 / 译文可分别双击编辑，也可用行尾的 **✎** 按钮编辑原文；手动改过或合并的句子会自动加上 **🔒**，批量 AI 润色 / 翻译会跳过它（点行尾的 🔒 / 🔓 可手动解锁或重新锁定，单句 AI 的「仅当前一句」仍可处理锁定句，重新识别会解除锁定）；支持导入 ASS/SSA，导出 ASS 样式字幕
- **查找替换**：全部 / 选中 / 当前，原文 / 译文，区分大小写、正则（支持 `$1`），快捷键 Ctrl+H
- **智能换行**：按显示宽度自动给过长字幕分行，保留字词边界；有勾选只处理选中，否则全部（不改时间轴）
- **断点续跑**：识别过程定时保存已识别内容；取消或中断后重开可点顶部「继续识别」，接着处理剩余音频
- **项目与恢复**：最近项目、另存工程副本、每分钟最多一份的历史版本（保留最近 20 份，可恢复，恢复前自动备份当前版本）、清理临时缓存
- 播放器与字幕列表联动：点时间码跳转、双击改时间、真正的单句循环、0.5×~2× 变速
- 播放区：视频按比例居中显示，字幕预览跟随实际视频画面；底部播放器控制栏带进度条，支持点击/拖动跳转、悬停看时间、播放/暂停、上一句/下一句、单句循环、音量/静音、倍速、CC 字幕、字幕样式、全屏；时间码仍可点击输入跳转；点击画面播放/暂停、双击全屏；倍速、音量、字幕显示偏好会记住，时间轴「跟随」可开关
- 暂停时画面中央弹出播放按钮（恢复播放自动消失）；音频文件显示音频占位图；字幕预览用清晰的描边渲染，并按设备像素对齐字号和描边；快捷键 F 全屏、M 静音、C 切换字幕
- **字幕样式**：设置 →「字幕样式」（或播放器底部控制栏的 Aa）可调字体、字号、文字颜色、描边颜色/宽度、加粗、对齐位置和垂直边距，实时预览；保存后播放器字幕和合成视频共用同一套样式
- 低置信度高亮、`▲可疑 / 可疑▼` 逐条跳转、含数字 / 过长筛选、全文搜索
- 拆分长句、合并相邻、整体时间偏移、**单句重识别**（带前后文提示词，只截那一小段音频）
- 撤销/重做、工程自动保存（视频同名 `.ssub.json`）

### 导出

| 格式 | 说明 |
|---|---|
| SRT / VTT | 标准字幕，可直接给播放器或剪辑软件 |
| ASS / SSA | 带颜色、字体和描边的样式字幕（使用「字幕样式」页的设置）；导入也支持 ASS/SSA |
| TXT | 纯文本，可带时间码 |
| Word | 逐条对照；勾选 **AI 段落稿** 则整理成连贯文章（首行缩进两行、1.5 倍行距） |
| JSON | 工程数据，便于二次处理 |

### AI（可选，任意 OpenAI 兼容接口）

| 功能 | 说明 |
|---|---|
| 校对润色 | 一键改同音错字、补标点，可只改选中或全部，改完可撤销；批量处理会自动跳过带 🔒 的句子 |
| 翻译 | 译成英/日/韩/繁中，写入译文行做双语字幕 |
| 段落稿 | 去口头语、按语义分段，导出成一篇稿子 |
| 接口工具 | 自动获取模型列表、Key 明文核对、连接测试显示真实 URL 与服务端原文 |

兼容 DeepSeek / 通义 / Kimi / 智谱 / Ollama 等；推理模型（如 `deepseek-flash`）会自动放大 token 预算、
输出被截断时自动拆批重试。Key 只存在本机 `data\settings.json`。

### 合成视频

- **软字幕轨**：只封装字幕，几秒完成，播放器里可开关
- **烧录**：使用「字幕样式」页的字体/字号/颜色/描边/位置；默认优先 NVENC / QSV / AMF 硬件编码，不可用自动回退 CPU

### 批处理队列

- 顶部「批处理」：一次选择多个视频，按队列顺序识别；可选模型、语言、跳过已有工程、完成后导出同名 SRT
- 显示每个文件的进度和状态，可随时停止队列；完成后自动保存工程
- 停止或中断后保留当前视频已识别的内容，作为可继续识别的断点

### 界面

简体中文 / English（文案由后端下发，加语言只需加一个 JSON）；深色 / 浅色 / **跟随系统**，
首帧即生效不闪屏；卡片式界面，按钮有悬浮 / 点击反馈和涟漪，弹窗、提示、标签页带进出场动效
（遵守系统的「减少动态效果」设置）；任务进度、日志、后端提示和系统文件对话框里的筛选项也会跟随界面语言切换；窗口或浏览器两种模式。

## 速度参考

同一台机器（i7-13700K，int8，16 线程，60 秒音频，空闲状态）：

| 模型 | beam | 耗时 | 实时倍数 | 12 分钟视频约 |
|---|---|---|---|---|
| medium | 5 | 33.6s | 1.79× | 6.7 分钟 |
| medium | 1 | 20.1s | 2.98× | 4.0 分钟 |
| large-v3-turbo | 5 | 19.0s | 3.16× | 3.8 分钟 |
| large-v3-turbo | 1 | 15.6s | 3.85× | 3.1 分钟 |

- 把「beam size」从 5 调到 1，约快 1.7 倍，分段数量不变——最划算的开关。
- 后台有 Unity/浏览器等占 CPU 时，实测会掉到 0.6× 甚至更低，识别时尽量让机器空出来。
- 准确率不是越大越好：同一段带口音的音频，`medium` 把一个专有名词识别对了，`large-v3-turbo` 反而错；
  专有名词建议配合「纠错词表」。

## 已知限制

**只测过 Windows 10/11。** 窗口部分用 pywebview + WebView2，跨平台没有验证。

**便携版不含模型。** 模型 0.1~2.9GB，为控制体积不打包，首次运行需要联网下载一次。

**GPU 加速需要 NVIDIA 驱动 + cuBLAS 运行库。**
程序会检测显卡驱动；缺少运行库时，可在「设置 → 识别 → GPU 加速」一键下载约 530MB 的 cuBLAS
（占用约 740MB 磁盘）。下载后自动使用 GPU（`int8_float32`，GTX 10xx 等 Pascal 显卡也兼容；
float16 在 Pascal 上不可用）。没有 NVIDIA 显卡、驱动缺失或初始化失败时会自动回退 CPU，
状态栏和任务日志都会说明。

**长视频加中文大模型在纯 CPU 上仍然慢。** 12 分钟视频用 `large-v3` + beam 5 可能要十几分钟。

**AI 功能需要自备接口。** 没有 Key 时只能做识别和导出，润色/翻译/段落稿不可用。

## 文档

| 文件 | 内容 |
|---|---|
| [README.txt](README.txt) | 给最终用户的说明（随包分发） |
| [README.en.md](README.en.md) | English README |
| [LICENSE](LICENSE) | MIT |
| [docs/](docs) | 界面截图（深色 / 浅色） |

单元测试：`python -m unittest discover -s tests -t .`；接口冒烟：`python tools/smoke.py --base http://127.0.0.1:8765 --video 某视频.mp4`。

## HTTP API

界面本身通过本地 HTTP 调用引擎，也可以外部集成：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/state` | 设置、模型列表、ffmpeg 状态、GPU / 编码器探测 |
| POST | `/api/jobs/model` · `/api/jobs/cuda` | 下载识别模型 · 下载 CUDA 运行库（cuBLAS） |
| POST | `/api/jobs/transcribe` | 开始识别 → 返回 job id |
| POST | `/api/jobs/resume` | 从上次断点继续识别剩余音频 |
| POST | `/api/jobs/retranscribe` | 重识别某一片段（带前后文提示词） |
| POST | `/api/jobs/ai` · `/api/jobs/compose` | AI 校对/翻译 · 整理成段落稿 |
| POST | `/api/jobs/burn` | 烧录 / 封装字幕轨 |
| GET | `/api/jobs/<id>/stream` | SSE：`progress` / `segment` / `log` / `done` / `error` |
| POST | `/api/export` · `/api/import` | 导出（srt/vtt/ass/txt/docx/json）· 导入现成字幕（srt/vtt/ass/ssa/txt/json） |
| GET | `/api/waveform?path=` | 音频波形（用于时间轴，按文件 mtime 缓存） |
| GET | `/api/project/history` · `POST /api/project/restore` | 列出 / 恢复工程历史版本 |
| POST | `/api/cache/clear` | 清理临时缓存 |
| GET | `/api/text?lang=` | 界面文案包（i18n） |

## 打包

```powershell
.\build.ps1                 # 生成 dist\SubtitleLoom（会带上 models\ 里的模型）
.\build.ps1 -SkipModels     # 不带模型，发布用这个（约 278 MB 压缩包）
```

产物是便携目录，整体压缩后即可分发：

```
dist\SubtitleLoom\
  SubtitleLoom.exe
  _internal\        <- Python 运行时 + 依赖 + app/static、app/locales
  README.txt
  models\           <- 用 -SkipModels 时不带
```

版本号只改 [app/info.py](app/info.py)（界面「关于」和 `/api/health` 都读它），`README.txt` 同步。

## 源码结构

```
app/
  main.py            入口：单实例、拉起引擎进程、开窗口、拖拽
  server.py          Flask API（SSE 任务流、导出、烧录、AI）
  asr.py             faster-whisper 封装（模型缓存、流式分段、文本规范化）
  gpu.py             CUDA / cuBLAS 运行库检测、下载与启用
  media.py           ffmpeg/ffprobe（探测、抽音轨、截帧、波形、烧录）
  subtitles.py       字幕解析/导出（SRT/VTT/TXT/DOCX/JSON/ASS）
  models_registry.py 模型目录 + 断点续传下载（hf-mirror / ModelScope 自动切源）
  ai.py              OpenAI 兼容接口：润色 / 翻译 / 段落稿
  i18n.py            界面文案下发（locales/*.json → /api/text）
  glossary.py        纠错词表
  info.py            版本 / GitHub / 许可证
  config.py          设置持久化（data/settings.json）
  paths.py           运行路径（源码 / 打包两种形态）
  static/            index.html · app.js · timeline.js · i18n.js · theme.js · style.css
  locales/           zh-Hans.json · en.json
tools/
  smoke.py           HTTP 冒烟测试
  make_icon.py       生成图标
tests/
test_subtitles.py  字幕解析 / 导出单元测试
test_media.py      媒体超时与编码器选择测试
test_projects.py   工程历史备份与恢复测试
test_i18n.py       后端消息语言切换测试
dev.cmd              源码快速启动
build.ps1            一键打包
```

## 技术栈

| 组件 | 用途 | 许可 |
|---|---|---|
| faster-whisper · CTranslate2 | 语音识别推理 | MIT |
| Whisper 模型权重 | 识别模型 | MIT |
| FFmpeg（内置） | 抽音轨 / 截帧 / 烧字幕 | LGPL / GPL |
| Flask · waitress | 本地 HTTP 与 SSE | BSD / ZPL |
| pywebview · pythonnet | 桌面窗口（WebView2） | BSD / MIT |
| python-docx | Word 导出 | MIT |

## 许可

**MIT**，详见 [LICENSE](LICENSE)。第三方组件许可见上表；内置 ffmpeg 为 LGPL/GPL，
再分发时请附带其许可与源码获取方式。

## 致谢

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) 与 [CTranslate2](https://github.com/OpenNMT/CTranslate2) — 识别引擎
- [OpenAI Whisper](https://github.com/openai/whisper) — 模型与算法
- [FFmpeg](https://ffmpeg.org/) — 音视频处理
- [pywebview](https://github.com/r0x0r/pywebview) — 桌面窗口
