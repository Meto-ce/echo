@echo off
setlocal
cd /d "%~dp0"

rem The media panel needs one optional package. Without it the notch still runs
rem and falls back to reading the window title of known players.
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY (
  echo Python 3.10 or newer is required. Install it from https://python.org
  pause
  exit /b 1
)

if not exist "data" mkdir "data"
if not exist "data\media-deps-v2.txt" (
  echo Installing the media package, one time...
  %PY% -m pip install --quiet --disable-pip-version-check winrt-Windows.Media.Control winrt-Windows.Foundation winrt-Windows.Foundation.Collections winrt-Windows.Storage.Streams >"data\media-deps-v2.txt" 2>&1
)

if not exist "EchoNotch.exe" (
  echo EchoNotch.exe is missing. Run build.cmd first.
  pause
  exit /b 1
)
start "" "EchoNotch.exe"
