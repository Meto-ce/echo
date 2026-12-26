@echo off
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY ( where python >nul 2>nul && set "PY=python" )
if not defined PY (
  echo Python was not found on this PC. Install it from https://python.org and tick "Add python.exe to PATH".
  pause
  exit /b 1
)

echo ============ Python ============
%PY% --version
echo.
echo ============ loading everything ============
%PY% python\main.py --check
echo.
echo ============ doctor report ============
%PY% python\main.py --doctor
echo.
echo ============ data\host.log ============
if exist "data\host.log" ( type "data\host.log" ) else ( echo no host.log yet - start EchoNotch.exe once )
echo.
echo Send me this whole window.
pause
