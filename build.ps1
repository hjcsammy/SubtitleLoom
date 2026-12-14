# Build script: produce a portable dist\SubtitleStudio folder
param(
    [string]$OutDir = "dist",
    [switch]$SkipModels
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "creating venv..."
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    if ($launcher) { & py -3 -m venv .venv } else { & python -m venv .venv }
    if (-not (Test-Path $py)) { throw "python not found; install Python 3.10+ and add it to PATH" }
    & $py -m pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple --upgrade pip
    & $py -m pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple flask faster-whisper python-docx pywebview pyinstaller requests pillow waitress
}

# The venv may have been created by dev.cmd (no pyinstaller); make sure it exists.
$pyi = Join-Path $root ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $pyi)) {
    Write-Host "installing pyinstaller..."
    & $py -m pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller
}

Write-Host "generating icon..."
& $py tools\make_icon.py

Write-Host "pyinstaller..."
$ErrorActionPreference = "Continue"
& (Join-Path $root ".venv\Scripts\pyinstaller.exe") subtitle_studio.spec --noconfirm --distpath $OutDir --workpath build 2>&1 | Out-Host
$ErrorActionPreference = "Stop"

$appDir = Join-Path $OutDir "SubtitleStudio"
$dataDir = Join-Path $appDir "data"
if (Test-Path $dataDir) { Remove-Item -Recurse -Force $dataDir }

if (-not $SkipModels) {
    $models = Join-Path $root "models"
    $dst = Join-Path $appDir "models"
    New-Item -ItemType Directory -Force $dst | Out-Null
    Get-ChildItem $models -Directory -ErrorAction SilentlyContinue | ForEach-Object {
        if (Test-Path (Join-Path $_.FullName "model.bin")) {
            Write-Host ("copying model: " + $_.Name)
            Copy-Item $_.FullName -Destination $dst -Recurse -Force
        }
    }
}

Copy-Item (Join-Path $root "README.txt") $appDir -Force
Write-Host ("done: " + $appDir)
