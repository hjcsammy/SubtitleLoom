<div align="center">

<img src="docs/app-icon.png" width="110" alt="SubtitleLoom">

<h1>SubtitleLoom</h1>

<p><strong>Turn videos into subtitles locally — edit while you watch, export a finished cut</strong></p>

<p>
  <a href="#quick-start">Quick Start</a> ·
  <a href="#features">Features</a> ·
  <a href="#performance">Performance</a> ·
  <a href="#known-limitations">Limitations</a> ·
  <a href="#building">Building</a> ·
  <a href="#license">License</a>
</p>

<p>
  <a href="README.md">简体中文</a> · <strong>English</strong>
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

Drop a video or audio file, fix the subtitles while the player runs, then export SRT / VTT / TXT / Word —
or burn the subtitles straight into the picture. Speech recognition runs entirely on your machine via
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) / CTranslate2, so it works offline.
Audio and video handling uses a bundled ffmpeg; nothing needs to be installed system-wide.

![Screenshot](docs/screenshot-light.png)

> [!IMPORTANT]
> **Windows 10/11 only for now.** The portable build ships **without** recognition models
> (0.1–2.9 GB each) — download one inside the app on first launch, then it is fully offline.
>
> The bundled ffmpeg is distributed under LGPL/GPL; keep its license notice when you redistribute.

## Quick Start

### Just want to use it

1. **[Download the latest release](https://github.com/hjcsammy/SubtitleLoom/releases/latest)** (~278 MB zip)
2. Extract it anywhere — portable, no installer, no Python needed
3. Double-click **`SubtitleLoom.exe`**
4. First run: **Models** (top right) → download one (recommended `large-v3-turbo`, 1.6 GB; `medium`, 1.5 GB, if space is tight)
5. Drag a video into the window (or click **Open video**) → **Start transcription**

The extracted folder looks like this:

```
SubtitleLoom\
  SubtitleLoom.exe    <- double-click this
  README.txt            <- notes for end users (Chinese)
  _internal\            <- runtime and dependencies, don't delete
data\                 <- created on first run: settings, logs, temp files, project history
  models\               <- models land here after downloading
```

`data\settings.json` holds all settings **and your AI key** — clear it before sharing the folder.

> [!NOTE]
> Windows tags DLLs extracted from a downloaded zip with the *mark of the web*, and .NET refuses to
> load such assemblies — the symptom is **the exe seemingly doing nothing and a browser tab opening
> instead**. The app clears that mark on startup; if it still falls back to the browser, right-click
> the extracted folder → Properties → tick **Unblock** → OK, then run it again.

### From source

Requires Python 3.10+:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple `
    flask faster-whisper python-docx pywebview requests pillow waitress
.\dev.cmd            # creates the venv, installs deps, starts from source
```

Arguments are forwarded to `run.py`: `--browser` opens the default browser, `--engine --port 8765`
serves the API only, and dragging a video onto `dev.cmd` opens it. ffmpeg goes into `vendor\`.

## Upgrading

The release zip only contains `SubtitleLoom.exe`, `_internal\` and `README.txt` — **not** `data\` or `models\`:

- **Upgrading from 1.1.x**: the old folder is called `SubtitleStudio\`. Close the app, rename that folder to
  `SubtitleLoom\`, then extract the new zip into its **parent** directory and choose merge/replace when asked;
  finally delete the old `SubtitleStudio.exe` inside. `data\` (settings, AI key, logs) and `models\`
  (downloaded models) are preserved.
- **Overwrite upgrade (1.2.0 and later)**: close the app, extract the new zip into the parent directory of
  `SubtitleLoom\`, and choose merge/replace when asked.
- **New folder**: copy `data\` and `models\` from the old folder.
- Models are large: each subfolder under `models\` is one model — delete the ones you no longer need.
- For backups, `data\settings.json` is all you need — but it holds your own AI key, so don't share it.

## Features

### Recognition

| Item | Details |
|---|---|
| Models | tiny · base · small · medium · large-v3-turbo · large-v3, downloadable in-app |
| Where it runs | CPU int8 by default; with an NVIDIA GPU, download the CUDA runtime in Settings to use the GPU automatically (`int8_float32`, Pascal/GTX 10xx compatible); fall back to CPU on failure |
| GPU runtime | When an NVIDIA driver is present but cuBLAS is missing, Settings → Recognition offers a one-click download (~530 MB, ~740 MB on disk) |
| Languages | Chinese / English / Japanese / Korean / Cantonese / auto-detect |
| Initial prompt | A sentence of background context cuts homophone errors noticeably |
| Corrections | `wrong=>right` per line, applied after recognition and after AI polish |
| Segmentation | Splits long (>8 s) cues into sentences on punctuation |

### Edit while you watch

- **Waveform timeline**: click to seek, drag a cue to move it, drag its edges to trim, scroll to zoom / drag empty space to pan / **Fit** shows the whole video
- **Subtitle QC**: too short / fast / long line / overlap / missing translation / low confidence, with per-cue jump and one-click fixes for overlaps and short cues
- Original and translation lines are independently editable (double-click either), and the **✎** row button edits the original text; manually edited or merged cues get a **🔒** automatically and are skipped by batch AI polish / translate (use the row's 🔒 / 🔓 button to unlock or lock manually; the single-cue “Current cue only” AI action still processes locked cues, and re-recognizing clears the lock). ASS/SSA import and ASS styled export are supported
- **Find & replace**: all / selected / current, original / translation, case sensitive, regex (`$1` groups); Ctrl+H
- **Smart wrap**: wraps long lines by display width without changing timing; selected cues only if any are checked, otherwise all
- **Resume recognition**: progress is saved during transcription; after cancelling or an interruption, reopen the video and click **Resume** to process the rest
- **Project & recovery**: recent projects, save a project copy, throttled autosave history (latest 20, restorable, current version backed up first), temporary cache cleanup
- Player and cue list stay in sync: click a timestamp to jump, double-click to edit it, true single-cue looping, 0.5×–2× speed
- Player: aspect-fitted stage with captions anchored to the actual video; a player-style control bar under the picture provides a seek bar (click/drag to seek, hover to preview the time), play/pause, previous/next cue, cue loop, volume/mute, speed, CC modes (both / original / translation / off), caption style and fullscreen; the timecode is still click-to-edit, click the picture to play/pause and double-click for fullscreen; speed, volume and caption preferences are remembered, and list follow is toggleable
- A large play button pops up in the centre while paused and disappears on resume; audio files show an audio placeholder; caption preview uses a crisp stroke renderer with device-pixel-aligned size and outline; shortcuts F fullscreen, M mute, C caption mode
- **Caption style**: Settings → Caption style (or the Aa button in the player control bar) adjusts font, size, text colour, outline colour/width, bold, alignment and vertical margin with a live preview; the player overlay and burned-in video share the saved style
- Low-confidence highlighting, `▲/▼ suspicious` navigation, filters (numbers / too long), full-text search
- Split long cues, merge neighbours, shift all times, **re-recognize a single cue** (with neighbour context)
- Undo/redo, autosaved project file next to the video (`.ssub.json`)

### Export

| Format | Notes |
|---|---|
| SRT / VTT | Standard subtitles for players and editors |
| ASS / SSA | Styled subtitles with colour, font and outline (uses the Caption style settings); ASS/SSA import is supported too |
| TXT | Plain text, optionally with timecodes |
| Word | One paragraph per cue — or tick **AI paragraphs** to get a flowing article (first-line indent, 1.5 spacing) |
| JSON | Project data for further processing |

### AI (optional, any OpenAI-compatible endpoint)

| Feature | Notes |
|---|---|
| Proofread | Fix homophones and punctuation in one click; selection or all cues; undoable; cues marked 🔒 are skipped in batch runs |
| Translate | EN / JA / KO / Traditional Chinese into the second line for bilingual subtitles |
| Paragraph draft | Drops fillers, groups into paragraphs, exports a readable script |
| Endpoint tools | Fetch model list, reveal the key to check it, connection test with the real URL and server message |

Works with DeepSeek / Qwen / Kimi / Zhipu / Ollama and friends. Reasoning models (e.g. `deepseek-flash`)
get a larger token budget automatically, and truncated output is retried with smaller batches.
The key stays in `data\settings.json` on your machine.

### Burn-in

- **Soft subtitle track**: mux only, takes seconds, toggleable in any player
- **Burn-in**: uses the Caption style font / size / colour / outline / position; auto prefers NVENC / QSV / AMF hardware encoding and falls back to CPU when unavailable

### Batch queue

- **Batch** in the header: select multiple videos and transcribe them in order; choose model, language, skip existing projects and export SRT with the same base name
- Per-file progress and status, with a stop button; finished projects are saved automatically
- Stopping or an interruption keeps the current video's partial result as a resumable checkpoint

### Interface

Chinese and English (strings are served by the backend — adding a language is one JSON file);
dark / light / **follow-system** themes applied before first paint; a card-based UI with hover/press feedback,
button ripples, and animated dialogs, toasts and tabs (respects reduced-motion); live job progress/logs, backend errors
and native file dialog filter labels follow the selected language; desktop window or browser mode.

## Performance

Same machine (i7-13700K, int8, 16 threads, 60 s audio, idle):

| Model | beam | Time | Real-time factor | 12-min video ≈ |
|---|---|---|---|---|
| medium | 5 | 33.6 s | 1.79× | 6.7 min |
| medium | 1 | 20.1 s | 2.98× | 4.0 min |
| large-v3-turbo | 5 | 19.0 s | 3.16× | 3.8 min |
| large-v3-turbo | 1 | 15.6 s | 3.85× | 3.1 min |

- Dropping **beam size from 5 to 1** is worth ~1.7× with the same number of cues — the cheapest win.
- With Unity/browser eating CPU in the background, throughput drops to 0.6× or worse — keep the machine quiet.
- Bigger is not always more accurate: on the same Chinese audio `medium` got a place name right where
  `large-v3-turbo` did not. Pair proper nouns with the corrections table.

## Known limitations

**Windows 10/11 only.** The window layer is pywebview + WebView2; other platforms are untested.

**The portable build has no models.** They are 0.1–2.9 GB, so the zip ships without them; first run needs a download.

**GPU acceleration needs an NVIDIA driver and the cuBLAS runtime.**
The app detects the driver first; if the runtime is missing, **Settings → Recognition → GPU acceleration**
offers a one-click download of about 530 MB (about 740 MB on disk). GPU mode uses `int8_float32`, which also
works on Pascal cards such as the GTX 10xx (float16 is unavailable there). Without an NVIDIA GPU, a driver, or
when initialisation fails, recognition falls back to CPU and says so in the status bar and job log.

**Long videos on plain CPU are still slow.** A 12-minute video with `large-v3` at beam 5 can take a quarter of an hour.

**AI features need your own endpoint.** Without a key you still get recognition and export, but no polish/translate/paragraphs.

## Building

```powershell
.\build.ps1                 # dist\SubtitleLoom (includes the models in models\)
.\build.ps1 -SkipModels     # release build, ~278 MB zipped
```

The output is a portable folder: `SubtitleLoom.exe` + `_internal\` (Python runtime, dependencies,
`app/static`, `app/locales`) + `README.txt`.

The version lives in one place — [app/info.py](app/info.py) — used by the About panel and `/api/health`.

### Structure

```
app/
  main.py            entry point: single instance, engine process, window, drag & drop
  server.py          Flask API (SSE jobs, export, burn, AI)
  asr.py             faster-whisper wrapper (model cache, streaming segments, normalisation)
  gpu.py             CUDA / cuBLAS runtime detection, download and activation
  media.py           ffmpeg/ffprobe (probe, extract audio, thumbnails, waveform, burn)
  subtitles.py       parse/export (SRT/VTT/TXT/DOCX/JSON/ASS)
  models_registry.py model catalog + resumable download (hf-mirror / ModelScope fallback)
  ai.py              OpenAI-compatible polish / translate / paragraph draft
  i18n.py            UI string pack (locales/*.json → /api/text)
  glossary.py        corrections table
  info.py            version / repo / license
  config.py          settings persistence (data/settings.json)
  static/            index.html · app.js · timeline.js · i18n.js · theme.js · style.css
  locales/           zh-Hans.json · en.json
tests/
test_subtitles.py  subtitle parsing / export unit tests
test_media.py      media timeout and encoder selection tests
test_projects.py   project history backup/restore tests
test_i18n.py       backend message language switching tests
tools/smoke.py       HTTP smoke test
dev.cmd              quick start from source
build.ps1            one-click packaging
```

## HTTP API

The UI itself talks to a local HTTP engine; you can script against it:

Unit tests: `python -m unittest discover -s tests -t .`; HTTP smoke test: `python tools/smoke.py --base http://127.0.0.1:8765 --video some-video.mp4`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/state` | settings, model list, ffmpeg status, GPU / encoder probe |
| POST | `/api/jobs/model` · `/api/jobs/cuda` | download a recognition model · download the CUDA runtime (cuBLAS) |
| POST | `/api/jobs/transcribe` | start recognition → job id |
| POST | `/api/jobs/resume` | resume recognition from the saved breakpoint |
| POST | `/api/jobs/retranscribe` | re-recognize a clip with context |
| POST | `/api/jobs/ai` · `/api/jobs/compose` | AI proofread/translate · paragraph draft |
| POST | `/api/jobs/burn` | burn in / mux subtitles |
| GET | `/api/jobs/<id>/stream` | SSE: `progress` / `segment` / `log` / `done` / `error` |
| POST | `/api/export` · `/api/import` | export (srt/vtt/ass/txt/docx/json) · import existing subtitles (srt/vtt/ass/ssa/txt/json) |
| GET | `/api/waveform?path=` | audio waveform envelope for the timeline (cached per file mtime) |
| GET | `/api/project/history` · `POST /api/project/restore` | list / restore project history versions |
| POST | `/api/cache/clear` | clear temporary cache |
| GET | `/api/text?lang=` | UI string pack (i18n) |

## Tech stack

| Component | Used for | License |
|---|---|---|
| faster-whisper · CTranslate2 | speech recognition | MIT |
| Whisper model weights | recognition models | MIT |
| FFmpeg (bundled) | audio extraction / frames / burn-in | LGPL / GPL |
| Flask · waitress | local HTTP and SSE | BSD / ZPL |
| pywebview · pythonnet | desktop window (WebView2) | BSD / MIT |
| python-docx | Word export | MIT |

## License

**MIT** — see [LICENSE](LICENSE). Third-party licenses are listed above; the bundled ffmpeg is
LGPL/GPL, so redistribute it with its license and a way to obtain the source.

## Acknowledgements

- [faster-whisper](https://github.com/SYSTRAN/faster-whisper) and [CTranslate2](https://github.com/OpenNMT/CTranslate2) — recognition engine
- [OpenAI Whisper](https://github.com/openai/whisper) — models and algorithms
- [FFmpeg](https://ffmpeg.org/) — media processing
- [pywebview](https://github.com/r0x0r/pywebview) — desktop window
