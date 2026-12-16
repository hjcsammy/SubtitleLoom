"""Entry point: start the local server and open the desktop window."""
import argparse
import ctypes
import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

from . import paths


def _unblock_bundled_files() -> int:
    """Strip the "downloaded from the internet" mark from bundled binaries.

    Windows tags files extracted from a downloaded zip with a Zone.Identifier stream.
    .NET refuses to load assemblies carrying that mark, so pythonnet and the WebView2
    wrapper fail to load, pywebview never starts, and the app falls back to a browser.
    Clearing the mark here happens before any .NET import.
    """
    if os.name != "nt" or not paths.FROZEN:
        return 0
    root = getattr(sys, "_MEIPASS", None)
    if not root or not os.path.isdir(root):
        return 0
    kernel32 = ctypes.windll.kernel32
    cleared = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            if not name.lower().endswith((".dll", ".exe", ".pyd")):
                continue
            if kernel32.DeleteFileW(os.path.join(dirpath, name) + ":Zone.Identifier"):
                cleared += 1
    return cleared


def _warn_window_failed() -> None:
    """Tell the user why they got a browser tab instead of the desktop window."""
    if os.name != "nt":
        return
    msg = (
        "桌面窗口启动失败，已改用浏览器打开。\n\n"
        "如果程序是从下载的 zip 里解压出来的，请：\n"
        "  1. 关闭本程序\n"
        "  2. 对解压目录右键 → 属性 → 勾选「解除锁定」→ 确定\n"
        "  3. 重新运行 SubtitleLoom.exe\n\n"
        "详细错误见 data\\logs\\app.log"
    )
    try:
        ctypes.windll.user32.MessageBoxW(None, msg, "SubtitleLoom", 0x30)
    except Exception:
        pass


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _setup_logging():
    log_dir = paths.ensure_dir(os.path.join(paths.DATA_DIR, "logs"))
    handlers = [logging.FileHandler(os.path.join(log_dir, "app.log"), encoding="utf-8")]
    if sys.stdout is not None:
        handlers.append(logging.StreamHandler(sys.stdout))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


def _watch_parent(parent_pid: int):
    """Exit when the UI process disappears (avoids orphan server processes)."""
    try:
        import ctypes

        SYNCHRONIZE = 0x00100000
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(SYNCHRONIZE, False, parent_pid)
        if not handle:
            os._exit(0)
        while True:
            if kernel32.WaitForSingleObject(handle, 5000) == 0:
                os._exit(0)
    except Exception:
        return


def run_engine(port: int, parent_pid: int = 0):
    """Serve the HTTP API only (runs in its own process, never blocked by the UI)."""
    _setup_logging()
    from .server import app

    if parent_pid:
        threading.Thread(target=_watch_parent, args=(parent_pid,), daemon=True).start()

    logging.getLogger("subtitle-loom").info("engine listening on %s", port)
    try:
        from waitress import serve

        serve(app, host="127.0.0.1", port=port, threads=24, channel_timeout=3600,
              cleanup_interval=60, connection_limit=200, asyncore_use_poll=True)
    except Exception:
        logging.getLogger("subtitle-loom").exception("waitress failed, using flask dev server")
        app.run(host="127.0.0.1", port=port, threaded=True, use_reloader=False, debug=False)


def _engine_cmd(port: int) -> list:
    cmd = [sys.executable]
    if not paths.FROZEN:
        script = os.path.abspath(sys.argv[0] or "run.py")
        cmd.append(script)
    cmd += ["--engine", "--port", str(port), "--parent", str(os.getpid())]
    return cmd


def spawn_engine(port: int) -> subprocess.Popen | None:
    flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
    try:
        proc = subprocess.Popen(
            _engine_cmd(port),
            cwd=paths.app_dir(),
            creationflags=flags,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
        )
    except Exception:
        logging.getLogger("subtitle-loom").exception("engine spawn failed")
        return None
    for _ in range(200):
        if proc.poll() is not None:
            return None
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as r:
                if r.status == 200:
                    return proc
        except Exception:
            time.sleep(0.15)
    return proc


def _dialog_file_types(lang: str = "zh-Hans", kind: str = "all") -> tuple:
    """File filters for the native dialogs, following the UI language."""
    en = str(lang or "").strip().lower().startswith("en")
    all_label = "All files (*.*)" if en else "所有文件 (*.*)"
    media = (
        "Media files (*.mp4;*.mkv;*.mov;*.avi;*.flv;*.wmv;*.ts;*.m4v;*.webm;*.mp3;*.wav;*.m4a)"
        if en else
        "媒体文件 (*.mp4;*.mkv;*.mov;*.avi;*.flv;*.wmv;*.ts;*.m4v;*.webm;*.mp3;*.wav;*.m4a)"
    )
    subtitle = (
        "Subtitle files (*.srt;*.vtt;*.ass;*.ssa;*.txt;*.json)"
        if en else "字幕文件 (*.srt;*.vtt;*.ass;*.ssa;*.txt;*.json)"
    )
    project = (
        "SubtitleLoom project (*.ssub.json)" if en else "SubtitleLoom 项目 (*.ssub.json)"
    )
    if kind == "media":
        return (media, all_label)
    if kind == "subtitle":
        return (subtitle, all_label)
    if kind == "project":
        return (project, all_label)
    return (all_label,)


class Bridge:
    """Exposed to JS as window.pywebview.api.*

    pywebview 6 walks every *public* attribute of the js_api object to build the JS bridge
    (webview.util.inject_pywebview -> get_functions) and recurses into anything non-callable.
    Keeping the Window here as a public `window` attribute made it crawl into the native
    WinForms object graph (window.native.AccessibilityObject.Bounds.Empty.Empty...) until
    RecursionError, which blocked the UI thread and left the window "未响应".
    Names starting with "_" are skipped by that walk, so keep the handle private.
    """

    def __init__(self):
        self._window = None

    def open_video(self, lang="zh-Hans"):
        import webview

        res = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=_dialog_file_types(lang, "media"),
        )
        return res[0] if res else ""

    def open_subtitle(self, lang="zh-Hans"):
        import webview

        res = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=False,
            file_types=_dialog_file_types(lang, "subtitle"),
        )
        return res[0] if res else ""

    def open_batch_videos(self, lang="zh-Hans"):
        import webview

        res = self._window.create_file_dialog(
            webview.OPEN_DIALOG,
            allow_multiple=True,
            file_types=_dialog_file_types(lang, "media"),
        )
        if not res:
            return []
        if isinstance(res, str):
            return [res]
        return list(res)

    def save_as(self, ext="srt", name="", directory="", lang="zh-Hans"):
        import webview

        res = self._window.create_file_dialog(
            webview.SAVE_DIALOG,
            directory=directory or "",
            save_filename=name or f"subtitle.{ext}",
            file_types=(
                (f"*.{ext}", _dialog_file_types(lang, "all")[0])
                if ext else (_dialog_file_types(lang, "all")[0],)
            ),
        )
        if not res:
            return ""
        return res if isinstance(res, str) else res[0]

    def save_project(self, name="", directory="", lang="zh-Hans"):
        import webview

        res = self._window.create_file_dialog(
            webview.SAVE_DIALOG,
            directory=directory or "",
            save_filename=(name or "subtitle") + ".ssub.json",
            file_types=_dialog_file_types(lang, "project"),
        )
        if not res:
            return ""
        return res if isinstance(res, str) else res[0]

    def pick_dir(self, directory=""):
        import webview

        res = self._window.create_file_dialog(webview.FOLDER_DIALOG, directory=directory or "")
        if not res:
            return ""
        return res if isinstance(res, str) else res[0]

    def reveal(self, path):
        try:
            if os.path.isdir(path):
                os.startfile(path)  # type: ignore[attr-defined]
            elif os.path.isfile(path):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            return True
        except Exception:
            return False

    def open_url(self, url):
        webbrowser.open(url)
        return True


def _drop_path(event) -> str:
    """Pick the first dropped local file path out of a pywebview drop event.

    WebView2 does not expose a path on File objects. pywebview only fills in
    `pywebviewFullPath` for drop events bound through its DOM API
    (see FilesDropped handling in webview/platforms/edgechromium.py).
    """
    files = ((event or {}).get("dataTransfer") or {}).get("files") or []
    for item in files:
        path = item.get("pywebviewFullPath") if isinstance(item, dict) else None
        if path:
            return str(path)
    return ""


def bind_drop(window, log) -> None:
    def on_drop(event):
        try:
            path = _drop_path(event)
            if path:
                log.info("dropped file: %s", path)
                window.evaluate_js(f"window.ssOpenPath && window.ssOpenPath({json.dumps(path)})")
        except Exception:
            log.exception("drop handling failed")

    window.dom.body.events.drop += on_drop
    try:
        from webview.dom import _dnd_state

        log.info("window drop handler bound (listeners=%s)", _dnd_state.get("num_listeners"))
    except Exception:
        log.info("window drop handler bound")


def run(port: int | None = None, use_window: bool = True, initial: str = ""):
    _setup_logging()
    log = logging.getLogger("subtitle-loom")
    t_start = time.time()

    env_port = int(os.environ.get("SSUB_PORT") or 0)
    port = port or env_port or _free_port()
    query = ""
    if initial and os.path.exists(initial):
        from urllib.parse import quote

        query = "?open=" + quote(os.path.abspath(initial))
    url = f"http://127.0.0.1:{port}/{query}"

    engine = None
    if use_window:
        engine = spawn_engine(port)
        if engine is None:
            log.warning("engine process failed to start, falling back to in-process server")
            use_window = False
        else:
            log.info("startup: engine ready in %.1fs", time.time() - t_start)

    if not use_window:
        threading.Thread(
            target=lambda: run_engine(port), daemon=True
        ).start()
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                    break
            except OSError:
                time.sleep(0.1)

    log.info("serving on %s", url)

    try:
        if use_window:
            try:
                import webview

                bridge = Bridge()
                icon = os.path.join(paths.resource_dir(), "app.ico")
                win = webview.create_window(
                    "SubtitleLoom",
                    url,
                    js_api=bridge,
                    width=1280,
                    height=860,
                    min_size=(980, 600),
                )
                log.info("startup: window object created in %.1fs", time.time() - t_start)
                bridge._window = win
                bound = []

                def _on_loaded():
                    log.info("startup: page loaded in %.1fs", time.time() - t_start)
                    if bound:
                        return
                    bound.append(True)
                    try:
                        bind_drop(win, log)
                    except Exception:
                        log.exception("binding drop handler failed (drag&drop disabled)")

                def _on_shown():
                    log.info("startup: window shown in %.1fs", time.time() - t_start)
                    # 不能在 Shown 事件里直接最大化（WinForms 会把它变成最小化），
                    # 也别在 webview.start() 之前调：pywebview 会阻塞等 shown 事件最多 20 秒。
                    def later():
                        time.sleep(0.4)
                        try:
                            win.maximize()
                        except Exception:
                            log.exception("maximize failed")

                    threading.Thread(target=later, daemon=True).start()

                win.events.shown += _on_shown
                win.events.loaded += _on_loaded
                log.info("startup: entering webview.start()")
                webview.start(icon=icon if os.path.isfile(icon) else None)
                return
            except Exception:
                log.exception("desktop window failed, opening browser instead")
                _warn_window_failed()
        webbrowser.open(url)
        while True:
            time.sleep(3600)
    finally:
        if engine is not None and engine.poll() is None:
            try:
                engine.terminate()
            except Exception:
                pass


_MUTEX = None


def _acquire_single_instance() -> bool:
    """True when this is the first instance; shows a hint and returns False otherwise."""
    global _MUTEX
    if os.name != "nt":
        return True
    try:
        import ctypes

        # Keep the pre-rename mutex name so an old SubtitleStudio.exe and this build
        # cannot run at the same time during an overwrite upgrade.
        _MUTEX = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\SubtitleStudio_1_0_instance")
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            ctypes.windll.user32.MessageBoxW(None, "SubtitleLoom 已经在运行，请查看任务栏里的窗口。", "SubtitleLoom", 0x40)
            return False
        return True
    except Exception:
        return True


def main():
    ap = argparse.ArgumentParser(description="SubtitleLoom")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--browser", action="store_true", help="用默认浏览器打开")
    ap.add_argument("--engine", action="store_true", help="只启动本地服务（内部使用）")
    ap.add_argument("--parent", type=int, default=0, help="父进程 PID（内部使用）")
    ap.add_argument("file", nargs="?", default="", help="启动时打开视频或字幕文件")
    args = ap.parse_args()

    cleared = _unblock_bundled_files()
    if cleared:
        _setup_logging()
        logging.getLogger("subtitle-loom").info(
            "cleared download mark on %s bundled files (needed for .NET to load)", cleared
        )

    if args.engine:
        run_engine(args.port or _free_port(), args.parent or 0)
        return

    if not _acquire_single_instance():
        return

    run(port=args.port or None, use_window=not args.browser, initial=args.file or "")


if __name__ == "__main__":
    main()
