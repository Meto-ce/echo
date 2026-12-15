@echo off
setlocal
cd /d "%~dp0"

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

echo [echo] Building echo.exe...
%PYTHON% -m PyInstaller --noconfirm --clean --windowed --name echo --paths . ^
  --collect-all PySide6 ^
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
  --add-data "models/cv2;models/cv2" ^
  --add-data "models/vosk;models/vosk" ^
  main.py
if errorlevel 1 goto :failed

echo [echo] Building optional model downloader...
%PYTHON% -m PyInstaller --noconfirm --clean --onefile --console --name model_downloader ^
  --paths . --hidden-import senses.stt --hidden-import senses.face model_downloader.py
if errorlevel 1 goto :failed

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
