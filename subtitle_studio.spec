# -*- mode: python ; coding: utf-8 -*-
import os

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT = os.path.abspath(".")

datas = [
    (os.path.join(ROOT, "app", "static"), "static"),
    (os.path.join(ROOT, "app", "locales"), "app/locales"),
    (os.path.join(ROOT, "app.ico"), "."),
    (os.path.join(ROOT, "README.txt"), "."),
]
binaries = []
hiddenimports = [
    "clr",
    "webview.platforms.edgechromium",
    "webview.platforms.winforms",
    "flask",
    "jinja2",
    "werkzeug",
    "sqlite3",
    "ctranslate2",
    "faster_whisper",
    "onnxruntime",
    "tokenizers",
    "huggingface_hub",
    "av",
    "docx",
    "waitress",
]

for pkg in ("webview", "clr_loader", "pythonnet", "ctranslate2", "faster_whisper", "onnxruntime", "av"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as e:
        print("collect_all failed for", pkg, e)

datas += collect_data_files("faster_whisper")

# ffmpeg / ffprobe ship next to the exe for a fully portable folder
_vendor = os.path.join(ROOT, "vendor")
for name in ("ffmpeg.exe", "ffprobe.exe"):
    p = os.path.join(_vendor, name)
    if os.path.isfile(p):
        binaries.append((p, "vendor"))

block_cipher = None

a = Analysis(
    [os.path.join(ROOT, "run.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["torch", "torchaudio", "torchvision", "matplotlib", "scipy", "pandas", "PySide6", "PyQt5",
              "tkinter.test", "test", "unittest"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SubtitleStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=os.path.join(ROOT, "app.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="SubtitleStudio",
)
