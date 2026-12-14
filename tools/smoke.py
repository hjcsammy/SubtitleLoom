"""Smoke test for the SubtitleStudio HTTP API.

Start an engine first, then:

    python tools/smoke.py --base http://127.0.0.1:8765 --video path/to/video.mp4
"""
import argparse
import json
import os
import sys
import tempfile
import time
import urllib.request

BASE = "http://127.0.0.1:8765"
VIDEO = ""


def post(path, payload):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return json.loads(e.read().decode("utf-8") or "{}")


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def sse(job_id, on_event, timeout=1800):
    req = urllib.request.Request(f"{BASE}/api/jobs/{job_id}/stream", headers={"Accept": "text/event-stream"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode("utf-8").strip()
            if not line.startswith("data: "):
                continue
            ev = json.loads(line[6:])
            if on_event(ev) is False:
                break


def main():
    global BASE, VIDEO
    ap = argparse.ArgumentParser(description="SubtitleStudio API smoke test")
    ap.add_argument("which", nargs="?", default="all", choices=["all", "asr", "burn"])
    ap.add_argument("--base", default=BASE, help="engine base url")
    ap.add_argument("--video", default="", help="local media file for probe/asr/burn")
    args = ap.parse_args()
    which, BASE, VIDEO = args.which, args.base.rstrip("/"), args.video

    st = get("/api/state")
    print("state ok, models:", [(m["id"], m["installed"]) for m in st["models"]])

    if not VIDEO:
        print("no --video given, skip probe/asr/burn")
        VIDEO = ""
    info = post("/api/probe", {"path": VIDEO})
    if info.get("ok"):
        print("probe:", info["info"]["duration"], info["info"]["width"], "x", info["info"]["height"])
    else:
        print("probe failed:", info.get("error"))

    cues = [
        {"start": 1.5, "end": 4.2, "text": "这是一段用于测试的字幕，", "conf": -0.2},
        {"start": 4.2, "end": 8.0, "text": "这是第二段测试字幕。", "conf": -0.3,
         "text2": "This is a test subtitle."},
    ]
    tmp = tempfile.mkdtemp(prefix="ssub_smoke_")
    r = post("/api/export", {"cues": cues, "format": "srt", "path": os.path.join(tmp, "t.srt")})
    print("srt export:", r)
    r = post("/api/export", {"cues": cues, "format": "docx", "path": os.path.join(tmp, "t.docx"),
                             "options": {"title": "测试标题", "font": "微软雅黑", "size": 12,
                                         "bilingual": True, "with_time": True}})
    print("docx export:", r)

    if which in ("all", "asr"):
        mid = next((m["id"] for m in st["models"] if m["installed"]), None)
        if not mid:
            print("no model installed, skip asr")
            return
        r = post("/api/jobs/transcribe", {"path": VIDEO, "model": mid, "language": "zh"})
        print("transcribe job:", r)
        got = []
        done = {}

        def on_ev(ev):
            if ev["type"] == "segment":
                got.append(ev["cue"])
                if len(got) % 5 == 0:
                    print("  seg", len(got), ev["cue"]["text"][:30])
            elif ev["type"] in ("done", "error"):
                done.update(ev)
                print("  final:", ev["type"], (ev.get("data") or {}).get("language"),
                      len((ev.get("data") or {}).get("cues") or []))
                return False
            elif ev["type"] == "progress" and ev["value"] in (0.0, 0.05):
                print("  progress", ev["value"], ev.get("text"))
            return True

        sse(r["job"], on_ev)
        if done.get("type") == "done":
            cs = done["data"]["cues"]
            print("cues:", len(cs), "first:", cs[0] if cs else None)

    if which in ("all", "burn"):
        out = os.path.join(tmp, "burn_test.mp4")
        r = post("/api/jobs/burn", {"path": VIDEO, "out": out, "cues": cues,
                                    "style": {"font": "Microsoft YaHei", "size": 22}})
        print("burn job:", r)

        def on_ev(ev):
            if ev["type"] in ("done", "error"):
                print("  burn:", ev)
                return False
            return True

        sse(r["job"], on_ev)
        import os
        print("burn file:", out, os.path.getsize(out) if os.path.exists(out) else "MISSING")


if __name__ == "__main__":
    main()
