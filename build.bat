@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

rem echo imports QtCore, QtGui and QtWidgets only. The rest of the wheel is
rem dead weight in the installer (QtWebEngine alone is over 100 MB), so it is
rem excluded instead of collected.
set "QT_SKIP="
for %%M in (Qt3DAnimation Qt3DCore Qt3DExtras Qt3DInput Qt3DLogic Qt3DRender QtBluetooth QtCharts QtConcurrent QtDataVisualization QtDBus QtDesigner QtGraphs QtGraphsWidgets QtHelp QtHttpServer QtLocation QtMultimedia QtMultimediaWidgets QtNetwork QtNetworkAuth QtNfc QtOpenGL QtOpenGLWidgets QtPdf QtPdfWidgets QtPositioning QtPrintSupport QtQml QtQuick QtQuick3D QtQuickControls2 QtQuickTest QtQuickWidgets QtRemoteObjects QtScxml QtSensors QtSerialBus QtSerialPort QtSpatialAudio QtSql QtStateMachine QtSvg QtSvgWidgets QtTest QtTextToSpeech QtUiTools QtWebChannel QtWebEngineCore QtWebEngineQuick QtWebEngineWidgets QtWebSockets QtXml) do set "QT_SKIP=!QT_SKIP! --exclude-module PySide6.%%M"

set "PYTHON="
where py >nul 2>&1
if not errorlevel 1 set "PYTHON=py -3"
if not defined PYTHON (
  where python >nul 2>&1
  if not errorlevel 1 set "PYTHON=python"
)
if not defined PYTHON (
  echo [echo] Python 3 was not found. Install Python 3 and run build.bat again.
  goto :failed
)

echo [echo] Installing build tools...
%PYTHON% -m pip install -r requirements.txt
if errorlevel 1 goto :failed
%PYTHON% -m pip install --upgrade pyinstaller
if errorlevel 1 goto :failed

rem PyInstaller packs data\ and memory\ into the build, and --add-data fails outright
rem when a folder is not there. A fresh copy of the project has neither until echo has
rem run once, so make them now.
if not exist "data" mkdir "data"
if not exist "memory" mkdir "memory"

echo [echo] Building echo.exe...
%PYTHON% -m PyInstaller --noconfirm --clean --windowed --name echo --paths . ^
  %QT_SKIP% ^
  --collect-all cv2 ^
  --collect-all mediapipe ^
  --collect-all vosk ^
  --collect-all sounddevice ^
  --collect-submodules providers ^
  --collect-submodules skills ^
  --collect-submodules mock ^
  --exclude-module torch ^
  --exclude-module torchvision ^
  --exclude-module torchaudio ^
  --exclude-module transformers ^
  --exclude-module nltk ^
  --add-data "VERSION;." ^
  --add-data "config;config" ^
  --add-data "lang;lang" ^
  --add-data "themes;themes" ^
  --add-data "memory;memory" ^
  --add-data "data;data" ^
  main.py
if errorlevel 1 goto :failed

echo [echo] Building optional model downloader...
%PYTHON% -m PyInstaller --noconfirm --clean --onefile --console --name model_downloader ^
  --paths . --hidden-import senses.stt --hidden-import senses.face model_downloader.py
if errorlevel 1 goto :failed

rem ===== echo identity package (sparse MSIX) - start =====
rem The package is what gives echo package identity, and identity is the only way
rem Windows hands it other apps' notifications. This writes and signs
rem dist\echo-identity.msix, embeds packaging\msix\echo.exe.manifest into
rem dist\echo\echo.exe, and leaves dist\echo-identity.cer for setup.iss to trust.
rem It needs the Windows SDK (makeappx, signtool, mt). Without the SDK the build
rem still produces setup.exe and echo still runs, just without identity.
rem Move this whole block if you rework the build: setup.iss only needs the files
rem it leaves in dist, and nothing else here depends on it.
echo [echo] Building the identity package (sparse MSIX)...
if defined ECHO_SKIP_IDENTITY (
  echo [echo] Skipped on purpose: ECHO_SKIP_IDENTITY is set. setup.exe installs echo without it.
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "packaging\msix\pack-msix.ps1" -DistDir "dist"
  if errorlevel 1 (
    echo [echo] The identity package did not build. setup.exe still installs echo, and echo
    echo [echo] still runs; it just will not read other apps' notifications.
    echo [echo] To see the reason on its own: powershell -NoProfile -ExecutionPolicy Bypass -File "packaging\msix\pack-msix.ps1"
  )
)
rem ===== echo identity package (sparse MSIX) - end =====

set "ISCC="
for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do set "ISCC=%%I"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo [echo] Inno Setup was not found. Downloading the official installer...
  set "INNO_INSTALLER=%TEMP%\echo-inno-setup.exe"
  curl.exe -L --fail --retry 3 --output "%INNO_INSTALLER%" "https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe"
  if errorlevel 1 goto :failed
  "%INNO_INSTALLER%" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
  if errorlevel 1 goto :failed
  del /q "%INNO_INSTALLER%" >nul 2>&1
  if exist "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
  if not defined ISCC if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
  if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
  if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
  if not defined ISCC (
    echo [echo] Inno Setup did not install to a standard location.
    goto :failed
  )
)

echo [echo] Building setup.exe...
"%ISCC%" setup.iss
if errorlevel 1 goto :failed

echo [echo] setup.exe is ready in "%CD%".
exit /b 0

:failed
echo [echo] Build failed.
exit /b 1
