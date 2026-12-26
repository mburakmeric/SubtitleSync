@echo off
setlocal
cd /d "%~dp0"
if defined SUBTITLE_SYNC_ENV (
  set "ENV=%SUBTITLE_SYNC_ENV%"
) else (
  set "ENV=%USERPROFILE%\miniconda3\envs\codex-dev"
)
if exist "%ENV%\python.exe" (
  set "PATH=%ENV%;%ENV%\Library\bin;%ENV%\Scripts;%PATH%"
  "%ENV%\python.exe" app.py
) else (
  python app.py
)
if errorlevel 1 pause
