@echo off
rem Quick launcher for running SubtitleStudio from source (no packaging).
rem Usage:
rem   dev.cmd                    -> desktop window (separate console for logs)
rem   dev.cmd --browser          -> open in the default browser
rem   dev.cmd --engine --port N  -> serve the local API only, in this console
rem   dev.cmd "D:\video.mp4"     -> start and open a video
rem NOTE: keep this file ASCII-only. cmd.exe parses .bat with the OEM code page,
rem       non-ASCII text here breaks command parsing on some systems.
setlocal
cd /d "%~dp0"

set "PY=.venv\Scripts\python.exe"

if not exist "%PY%" (
  echo [1/3] no .venv found, creating virtual environment...
  where py >nul 2>nul
  if errorlevel 1 (python -m venv .venv) else (py -3 -m venv .venv)
  if not exist "%PY%" (
    echo.
    echo Failed: install Python 3.10+ first and enable "Add python.exe to PATH".
    pause
    exit /b 1
  )
  echo [2/3] installing dependencies from the Tsinghua mirror, this takes a while...
  "%PY%" -m pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple --upgrade pip
  "%PY%" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple flask faster-whisper python-docx pywebview requests pillow waitress
  if errorlevel 1 (
    echo.
    echo Dependency install failed, check the network and try again.
    pause
    exit /b 1
  )
  echo [3/3] ready
)

if not exist "vendor\ffmpeg.exe" echo [warn] vendor\ffmpeg.exe is missing, audio extraction will fail (see README).
if not exist "models" echo [warn] models\ is empty, download a model from the "Model" button in the app first.

rem --engine: local API only, stay in this console so logs and Ctrl+C work
if /i "%~1"=="--engine" (
  "%PY%" run.py %*
  goto end
)

rem default: run the source build in its own console, this window returns at once
rem (logs also go to data\logs\app.log)
start "SubtitleStudio (source)" "%PY%" run.py %*

:end
endlocal
