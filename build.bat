@echo off
rem ============================================================================
rem  echo - build everything: tests -> dist\echo\echo.exe -> setup.exe
rem
rem    build.bat                 full build (tests, app, self-check, model downloader, installer)
rem    build.bat /skiptests      skip the test run
rem    build.bat /noinstaller    stop after dist\echo\echo.exe (no Inno Setup needed)
rem    build.bat /clean          delete build and dist and start from nothing
rem
rem  Everything is logged to build.log. There is no virtual environment any more:
rem  the build uses the Python it found, and installs only the packages that are
rem  missing, into your own user folder (pip --user) when that Python allows it.
rem  Nothing here needs an administrator, and a second build downloads nothing.
rem  The PyInstaller settings live in echo.spec only.
rem
rem  Every step that can be skipped says so in one line and the build keeps going:
rem  a missing Windows SDK costs you the notification package, a missing Inno Setup
rem  costs you setup.exe, and a package that will not install (vosk, mediapipe,
rem  opencv) only costs you that feature. A step that cannot be skipped (Python,
rem  PySide6, numpy, pytest, PyInstaller, the tests) stops the build with one plain
rem  sentence and the last lines of build.log.
rem
rem  Exit codes: 0 = everything built, 1 = the build failed, 2 = echo.exe is ready
rem  but setup.exe could not be made (Inno Setup missing).
rem
rem  A note on probing: nothing here decides that a program exists from its exit
rem  code. `py -3.12 -c "..."` prints "No runtime installed that matches 3.12" and
rem  can still return success, so every probe reads the program's own output and
rem  checks it: the Python version it prints, the path `where` prints, the
rem  self-check file. See :probe.
rem ============================================================================
setlocal EnableExtensions
cd /d "%~dp0"

set "SKIP_TESTS="
set "NO_INSTALLER="
set "DO_CLEAN="
set "MISSING="
set "STEP=start"

:args
if "%~1"=="" goto :args_done
if /i "%~1"=="/skiptests" set "SKIP_TESTS=1"
if /i "%~1"=="/noinstaller" set "NO_INSTALLER=1"
if /i "%~1"=="/clean" set "DO_CLEAN=1"
if /i "%~1"=="/?" goto :usage
shift
goto :args

:usage
echo   build.bat [/skiptests] [/noinstaller] [/clean]
exit /b 0

:args_done
set "LOG=%CD%\build.log"
echo [echo] build started %DATE% %TIME% > "%LOG%"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
call :say "echo build - details in build.log"

if defined DO_CLEAN (
  call :say "Cleaning build and dist..."
  if exist "build" rmdir /s /q "build"
  if exist "dist" rmdir /s /q "dist"
)

rem ---- 1. Python 3.10+ -------------------------------------------------------
rem  Never trust an exit code here. On a machine where the py launcher is installed
rem  but a version is not, `py -3.12 -c "..."` prints "No runtime installed that
rem  matches 3.12" and can still look like success, which made this pick a Python
rem  that does not exist. So each candidate is accepted only when it PRINTS a
rem  version number of its own, and the version goes into the log so this can never
rem  lie again.
set "STEP=python"
set "PYTHON="
set "PYTHON_LABEL="
set "PYTHON_VERSION="
for %%V in (3.12 3.11 3.13 3.10 3.14) do (
  if not defined PYTHON call :probe "py -%%V" "py -%%V"
)
if not defined PYTHON call :probe "py -3" "py -3"
if not defined PYTHON call :probe "python" "python"
if not defined PYTHON (
  call :say "No Python 3.10 or newer was found."
  call :say "Install it from python.org (tick 'Add python.exe to PATH') and run build.bat again."
  goto :failed
)
call :say "Using Python %PYTHON_VERSION% (%PYTHON_LABEL%)"
%PYTHON% -c "import sys; print(sys.version)" >> "%LOG%" 2>&1

rem  One plain program through the chosen command: if this does not print 1, the
rem  command is a stub or a broken install and every step after this would fail.
set "STEP=python sanity check"
set "SANITY="
for /f "delims=" %%O in ('%PYTHON% -c "print(1)" 2^>nul') do if not defined SANITY set "SANITY=%%O"
if not "%SANITY%"=="1" (
  call :say "Python was found (%PYTHON_LABEL%) but it would not run a one-line program."
  call :say "That is usually the Microsoft Store stub or a half-installed Python. Install Python 3.12 from python.org and run build.bat again."
  goto :failed
)

rem ---- 2. an old .venv-build folder is left alone ------------------------------
rem  Earlier versions of this script built inside a private environment. Nothing
rem  reads that folder now. It is the person's folder, so it is never deleted here.
if exist ".venv-build" (
  call :say "Found a .venv-build folder from an earlier build. This build no longer uses it and did not touch it; you can delete it whenever you like."
)

rem ---- 3. where packages go ---------------------------------------------------
rem  --user keeps this out of the system Python and needs no administrator. A few
rem  Python builds (the Microsoft Store one) refuse it, and then packages go into
rem  that interpreter's own site-packages instead; the line below says which.
set "STEP=pip"
set "PIPUSER="
set "USER_SITE="
for /f "delims=" %%U in ('%PYTHON% -c "import site;print(site.ENABLE_USER_SITE)" 2^>nul') do if not defined USER_SITE set "USER_SITE=%%U"
if /i "%USER_SITE%"=="True" (
  set "PIPUSER=--user"
  call :say "Packages go into your own user folder (pip --user): no administrator, and nothing in this project."
) else (
  call :say "This Python does not allow a per-user install (site.ENABLE_USER_SITE is '%USER_SITE%'), so packages go into its own site-packages."
)
call :say "Updating pip..."
%PYTHON% -m pip install %PIPUSER% --upgrade pip --disable-pip-version-check --timeout 60 --retries 10 >> "%LOG%" 2>&1

rem ---- 4. what echo needs to run at all --------------------------------------
rem  echo imports QtCore, QtGui and QtWidgets and nothing else from Qt, so this asks for
rem  PySide6-Essentials (about 82 MB) instead of the full PySide6 (about 250 MB, of which
rem  WebEngine alone is 132 MB that echo never loads). A package that already imports is
rem  skipped, so a second build downloads nothing. Every download here is built to
rem  survive a connection that breaks: wheels only, a 60 s timeout, ten retries, resumed
rem  partial downloads, and pip's cache kept between runs so a second attempt does not
rem  start from nothing.
set "STEP=core requirements"
call :say "Checking what echo cannot run without (PySide6-Essentials, numpy)..."
set "CORE_FAILED="
call :need_package "PySide6-Essentials" "PySide6" "6.6"
if errorlevel 1 set "CORE_FAILED=PySide6-Essentials"
if not defined CORE_FAILED (
  call :need_package "numpy" "numpy"
  if errorlevel 1 set "CORE_FAILED=numpy"
)
if defined CORE_FAILED (
  call :say "%CORE_FAILED% would not install: the download was interrupted, or this Python has no wheel for it."
  call :say "Nothing else was touched. This one command picks up where it stopped (it resumes the download), then run build.bat again:"
  call :say "  %PYTHON% -m pip install %PIPUSER% --prefer-binary --only-binary :all: --timeout 60 --retries 10 --resume-retries 20 %CORE_FAILED%"
  goto :failed
)
call :say "Qt is PySide6-Essentials only: echo imports QtCore, QtGui and QtWidgets."

rem ---- 5. the optional parts, one at a time ----------------------------------
rem  A package that will not install here only turns its feature off in the build;
rem  it never stops it. One already installed is skipped. Each line in build.log
rem  says which one and why.
set "STEP=optional requirements"
call :say "Checking the optional parts (vosk, mediapipe, opencv, winrt, pycaw, soundcard)..."
call :optional "winrt-Windows.Media.Control" "winrt.windows.media.control"
call :optional "winrt-Windows.Devices.Radios" "winrt.windows.devices.radios"
call :optional "winrt-Windows.Foundation" "winrt.windows.foundation"
call :optional "winrt-Windows.Foundation.Collections" "winrt.windows.foundation.collections"
call :optional "winrt-Windows.Storage.Streams" "winrt.windows.storage.streams"
call :optional "winrt-Windows.UI.Notifications" "winrt.windows.ui.notifications"
call :optional "winrt-Windows.UI.Notifications.Management" "winrt.windows.ui.notifications.management"
call :optional "pycaw" "pycaw"
call :optional "comtypes" "comtypes"
call :optional "soundcard" "soundcard"
call :optional "vosk" "vosk"
call :optional "sounddevice" "sounddevice"
call :optional "opencv-python" "cv2"
call :optional "mediapipe" "mediapipe"
if defined MISSING call :say "Missing optional parts: %MISSING%"
call :say "A missing optional part only turns that feature off; the build continues."

rem ---- 5b. will the built app have media? --------------------------------------
rem  The media section needs winrt's media-control and storage-streams projections, and the
rem  bars are real loudness only when pycaw (or soundcard) is there. Those are optional for
rem  the build, because a package that will not install must never stop it - so say plainly
rem  what the exe will have, instead of shipping a dead media section with no reason in it.
set "STEP=media check"
call :say "Checking what the built app will have for media..."
set "MEDIA_OK="
%PYTHON% -c "import winrt.windows.media.control" >nul 2>&1
if not errorlevel 1 %PYTHON% -c "import winrt.windows.storage.streams" >nul 2>&1
if not errorlevel 1 set "MEDIA_OK=1"
if not defined MEDIA_OK (
  call :say "The media section will be OFF in this build: winrt-Windows.Media.Control or winrt-Windows.Storage.Streams did not install."
  call :say "One command adds them, then run build.bat again:"
  call :say "  %PYTHON% -m pip install %PIPUSER% --prefer-binary --only-binary :all: --timeout 60 --retries 10 --resume-retries 20 winrt-Windows.Media.Control winrt-Windows.Storage.Streams"
  set "MISSING=%MISSING% media(winrt)"
) else (
  set "BARS_OK="
  %PYTHON% -c "import pycaw" >nul 2>&1
  if not errorlevel 1 set "BARS_OK=1"
  if defined BARS_OK (
    call :say "Media ready: winrt media control and the pycaw peak meter are both in this build."
  ) else (
    call :say "Media works, but the bars will come from the clock animation: pycaw (the real peak meter) is missing."
    set "MISSING=%MISSING% bars(pycaw)"
  )
)

rem ---- 6. the tools that build echo ------------------------------------------
set "STEP=build tools"
call :say "Checking pytest and PyInstaller..."
set "TOOL_FAILED="
call :need_package "pytest" "pytest"
if errorlevel 1 set "TOOL_FAILED=pytest"
if not defined TOOL_FAILED (
  call :need_package "PyInstaller" "PyInstaller"
  if errorlevel 1 set "TOOL_FAILED=PyInstaller"
)
if defined TOOL_FAILED (
  call :say "%TOOL_FAILED% would not install, and the build needs it. build.log has the reason."
  call :say "One command picks up where it stopped, then run build.bat again:"
  call :say "  %PYTHON% -m pip install %PIPUSER% --prefer-binary --only-binary :all: --timeout 60 --retries 10 --resume-retries 20 %TOOL_FAILED%"
  goto :failed
)

rem ---- 7. tests ---------------------------------------------------------------
if not defined SKIP_TESTS (
  set "STEP=tests"
  call :say "Running tests..."
  set "QT_QPA_PLATFORM=offscreen"
  %PYTHON% -m pytest -q >> "%LOG%" 2>&1
  if errorlevel 1 (
    set "QT_QPA_PLATFORM="
    call :say "Tests failed, so nothing was built. build.log has the failing test names."
    call :say "To build anyway:  build.bat /skiptests"
    goto :failed
  )
  set "QT_QPA_PLATFORM="
  call :say "Tests passed."
)

rem ---- 8. the app -------------------------------------------------------------
set "STEP=PyInstaller"
call :say "Building dist\echo\echo.exe (a few minutes)..."
%PYTHON% -m PyInstaller --noconfirm --clean echo.spec >> "%LOG%" 2>&1
if errorlevel 1 (
  call :say "PyInstaller failed. build.log names the missing module or the file it could not read."
  goto :failed
)
if not exist "dist\echo\echo.exe" (
  call :say "PyInstaller finished but dist\echo\echo.exe is missing. build.log says what it wrote instead."
  goto :failed
)

rem ---- 9. the optional model downloader (used by setup.exe) -------------------
set "STEP=model downloader"
call :say "Building the model downloader..."
%PYTHON% -m PyInstaller --noconfirm --clean --onefile --console --name model_downloader ^
  --paths . --hidden-import senses.stt --hidden-import senses.face --hidden-import senses.voicemodels ^
  model_downloader.py >> "%LOG%" 2>&1
if errorlevel 1 (
  call :say "The model downloader did not build. setup.exe will install echo without it (the models can be downloaded from the settings page instead)."
  set "MISSING=%MISSING% model_downloader"
)

rem ===== echo identity package (sparse MSIX) - start =====
rem The package is what gives echo package identity, and identity is the only way
rem Windows hands it other apps' notifications. This writes and signs
rem dist\echo-identity.msix, embeds packaging\msix\echo.exe.manifest into
rem dist\echo\echo.exe, and leaves dist\echo-identity.cer for setup.iss to trust.
rem It needs makeappx, signtool and mt: from the Windows SDK when it is installed,
rem otherwise fetched once from the NuGet build-tools package (pack-msix.ps1 does
rem that itself). Without either, the build still produces setup.exe and echo
rem still runs, just without identity.
set "STEP=identity package"
if not exist "dist\echo\echo.exe" (
  call :say "dist\echo\echo.exe is missing, so the identity package would be built around nothing. Stopping here."
  call :say "That means the PyInstaller step did not run or did not finish. build.log has its last lines."
  goto :failed
)
call :say "Building the identity package (sparse MSIX)..."
powershell -NoProfile -ExecutionPolicy Bypass -File "packaging\msix\pack-msix.ps1" -DistDir "dist" >> "%LOG%" 2>&1
if errorlevel 1 (
  call :say "The identity package did not build (it needs makeappx, signtool and mt, from the Windows SDK or NuGet)."
  call :say "setup.exe will install echo without it, so Windows notifications from other apps will not work."
  set "MISSING=%MISSING% identity-package"
) else (
  if exist "dist\echo-identity.msix" (
    call :say "Identity package ready: dist\echo-identity.msix"
  ) else (
    call :say "The identity step said it worked but dist\echo-identity.msix is missing."
    set "MISSING=%MISSING% identity-package"
  )
)
rem ===== echo identity package (sparse MSIX) - end =====

rem ---- 10. does the built app start? -----------------------------------------
rem echo.exe has no console, so --selfcheck writes dist\echo\data\selfcheck.txt and
rem returns 0 or 1. Start-Process -Wait is the only reliable way to get a windowed
rem program's exit code from a batch file.
set "STEP=self-check"
call :say "Self-check of the built app..."
if exist "dist\echo\data\selfcheck.txt" del /q "dist\echo\data\selfcheck.txt"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p = Start-Process -FilePath 'dist\echo\echo.exe' -ArgumentList '--selfcheck' -Wait -PassThru; exit $p.ExitCode" >> "%LOG%" 2>&1
if errorlevel 1 (
  call :say "The built echo.exe failed its self-check."
  if exist "dist\echo\data\selfcheck.txt" (
    echo ---- selfcheck ---- >> "%LOG%"
    type "dist\echo\data\selfcheck.txt" >> "%LOG%"
    call :say "The failing line is in build.log under 'selfcheck'."
  )
  goto :failed
)
if exist "dist\echo\data\selfcheck.txt" (
  echo ---- selfcheck ---- >> "%LOG%"
  type "dist\echo\data\selfcheck.txt" >> "%LOG%"
)
rem the self-check made a data folder next to the exe; it is the tester's, not part of the package
if exist "dist\echo\data" rmdir /s /q "dist\echo\data"
if exist "dist\echo\memory" rmdir /s /q "dist\echo\memory"

if defined NO_INSTALLER (
  call :summary
  call :say "Done. Run dist\echo\echo.exe"
  exit /b 0
)

rem ---- 11. setup.exe ----------------------------------------------------------
set "STEP=Inno Setup"
if not exist "dist\echo\echo.exe" (
  call :say "dist\echo\echo.exe is missing, so setup.exe would install nothing. Stopping instead of shipping it."
  goto :failed
)
call :find_iscc
if not defined ISCC (
  call :say "Inno Setup was not found. Trying to install it with winget..."
  set "WINGET="
  for /f "delims=" %%W in ('where winget 2^>nul') do if not defined WINGET set "WINGET=%%W"
  if defined WINGET (
    winget install --id JRSoftware.InnoSetup -e --silent --accept-package-agreements --accept-source-agreements >> "%LOG%" 2>&1
  ) else (
    call :say "winget is not on this machine either."
  )
  call :find_iscc
)
if not defined ISCC (
  call :say "Inno Setup is not installed and could not be installed automatically."
  call :say "Install it from https://jrsoftware.org/isdl.php and run build.bat again."
  call :summary
  call :say "echo itself is ready: dist\echo\echo.exe"
  exit /b 2
)

call :say "Building setup.exe with %ISCC%"
"%ISCC%" setup.iss >> "%LOG%" 2>&1
if errorlevel 1 (
  call :say "Inno Setup refused setup.iss. build.log has its message (usually a missing dist\ file)."
  goto :failed
)
if not exist "setup.exe" (
  call :say "Inno Setup finished but setup.exe is missing."
  goto :failed
)

call :summary
call :say "Done. setup.exe is ready in %CD%"
exit /b 0

:failed
call :say "Build FAILED at the '%STEP%' step."
call :say "The last lines of build.log:"
powershell -NoProfile -Command "Get-Content -Tail 25 -LiteralPath '%LOG%'"
exit /b 1

rem ---- helpers ---------------------------------------------------------------
:summary
if defined MISSING (
  call :say "Built without: %MISSING%"
) else (
  call :say "Everything built: app, model downloader, identity package, installer."
)
exit /b 0

:say
echo [echo] %~1
echo [echo] %~1 >> "%LOG%"
exit /b 0

:probe
rem %~1 = a command to try, %~2 = the label to remember for the log.
rem Accept it only when it prints its own version and that version is 3.10 or newer.
set "PROBE_VER="
for /f "delims=" %%O in ('%~1 -c "import sys;print(str(sys.version_info[0])+chr(46)+str(sys.version_info[1])+chr(46)+str(sys.version_info[2]))" 2^>nul') do if not defined PROBE_VER set "PROBE_VER=%%O"
if not defined PROBE_VER exit /b 0
rem  A launcher that cannot find the version may print its complaint on stdout, so the
rem  answer has to look like a version before it is read as one: digits, digits, digits.
echo(%PROBE_VER%|findstr /r /c:"^[0-9][0-9]*[.][0-9][0-9]*[.][0-9][0-9]*$" >nul
if errorlevel 1 exit /b 0
set "PROBE_OK="
for /f "tokens=1,2 delims=." %%A in ("%PROBE_VER%") do (
  if %%A GTR 3 set "PROBE_OK=1"
  if %%A EQU 3 if %%B GEQ 10 set "PROBE_OK=1"
)
if not defined PROBE_OK exit /b 0
set "PYTHON=%~1"
set "PYTHON_VERSION=%PROBE_VER%"
set "PYTHON_LABEL=%~2"
exit /b 0

:optional
rem %~1 = the pip name, %~2 = the name Python imports. Failing here is allowed.
call :need_package "%~1" "%~2"
if errorlevel 1 (
  echo [echo] optional package skipped: %~1 >> "%LOG%"
  set "MISSING=%MISSING% %~1"
)
exit /b 0

:pip
rem %* is what to install. --user first (%PIPUSER%), then a fallback for an older pip
rem that does not know --resume-retries, then for a package with no wheel at all.
rem pip's cache is never disabled, so a second attempt reuses what is on disk.
%PYTHON% -m pip install %PIPUSER% --prefer-binary --only-binary :all: --timeout 60 --retries 10 --resume-retries 20 %* >> "%LOG%" 2>&1
if not errorlevel 1 goto :pip_done
%PYTHON% -m pip install %PIPUSER% --prefer-binary --only-binary :all: --timeout 60 --retries 10 %* >> "%LOG%" 2>&1
if not errorlevel 1 goto :pip_done
%PYTHON% -m pip install %PIPUSER% --prefer-binary --timeout 60 --retries 10 %* >> "%LOG%" 2>&1
if not errorlevel 1 goto :pip_done
rem A per-user install can be refused outright (the Microsoft Store build of Python
rem does that), so the last resort is a plain install into that interpreter, and the
rem build says once which one happened.
if not defined PIPUSER exit /b 1
echo [echo] --user was refused by this Python; installing without it >> "%LOG%"
set "PIPUSER="
%PYTHON% -m pip install --prefer-binary --only-binary :all: --timeout 60 --retries 10 --resume-retries 20 %* >> "%LOG%" 2>&1
if not errorlevel 1 goto :pip_plain
%PYTHON% -m pip install --prefer-binary --only-binary :all: --timeout 60 --retries 10 %* >> "%LOG%" 2>&1
if not errorlevel 1 goto :pip_plain
%PYTHON% -m pip install --prefer-binary --timeout 60 --retries 10 %* >> "%LOG%" 2>&1
if errorlevel 1 exit /b 1
:pip_plain
if not defined PIP_SAID (
  set "PIP_SAID=1"
  call :say "This Python refused --user, so the packages went into its own site-packages instead."
)
exit /b 0

:pip_done
exit /b 0

:need_package
rem %~1 = the pip name, %~2 = the name Python imports, %~3 = an optional minimum
rem "major.minor". Nothing is downloaded twice: a package that already imports is
rem left exactly as it is, unless it is older than %~3. Returns 1 when the package
rem still does not import afterwards.
%PYTHON% -c "import %~2" >nul 2>&1
if errorlevel 1 goto :need_package_install
if "%~3"=="" goto :need_package_have
%PYTHON% -c "import %~2 as m; v=[int(x) for x in str(getattr(m, '__version__', '0.0')).split('.')[:2]]; raise SystemExit(0 if v >= [int(x) for x in '%~3'.split('.')] else 1)" >nul 2>&1
if not errorlevel 1 goto :need_package_have
call :say "%~1 is here but older than %~3, so it is being updated..."
goto :need_package_install
:need_package_have
call :say "%~1 is already installed."
exit /b 0
:need_package_install
call :say "Installing %~1 (it resumes if the line drops)..."
call :pip "%~1"
if errorlevel 1 exit /b 1
%PYTHON% -c "import %~2" >nul 2>&1
if errorlevel 1 exit /b 1
exit /b 0

:find_iscc
set "ISCC="
for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do if not defined ISCC set "ISCC=%%I"
for %%D in ("%ProgramFiles(x86)%\Inno Setup 6" "%ProgramFiles%\Inno Setup 6" "%LOCALAPPDATA%\Programs\Inno Setup 6" "%ProgramFiles(x86)%\Inno Setup 7" "%ProgramFiles%\Inno Setup 7" "%LOCALAPPDATA%\Programs\Inno Setup 7") do (
  if not defined ISCC if exist "%%~D\ISCC.exe" set "ISCC=%%~D\ISCC.exe"
)
exit /b 0
