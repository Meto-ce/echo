# -*- mode: python ; coding: utf-8 -*-
# The single source of truth for the echo build. build.bat only calls `pyinstaller echo.spec`.
import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

# echo imports QtCore, QtGui and QtWidgets and nothing else from Qt, so the rest
# of the wheel is left out instead of collected: QtWebEngine alone is over 100 MB.
QT_UNUSED = ['Qt3DAnimation', 'Qt3DCore', 'Qt3DExtras', 'Qt3DInput', 'Qt3DLogic', 'Qt3DRender', 'QtBluetooth', 'QtCharts', 'QtConcurrent', 'QtDataVisualization', 'QtDBus', 'QtDesigner', 'QtGraphs', 'QtGraphsWidgets', 'QtHelp', 'QtHttpServer', 'QtLocation', 'QtMultimedia', 'QtMultimediaWidgets', 'QtNetwork', 'QtNetworkAuth', 'QtNfc', 'QtOpenGL', 'QtOpenGLWidgets', 'QtPdf', 'QtPdfWidgets', 'QtPositioning', 'QtPrintSupport', 'QtQml', 'QtQuick', 'QtQuick3D', 'QtQuickControls2', 'QtQuickTest', 'QtQuickWidgets', 'QtRemoteObjects', 'QtScxml', 'QtSensors', 'QtSerialBus', 'QtSerialPort', 'QtSpatialAudio', 'QtSql', 'QtStateMachine', 'QtSvg', 'QtSvgWidgets', 'QtTest', 'QtTextToSpeech', 'QtUiTools', 'QtWebChannel', 'QtWebEngineCore', 'QtWebEngineQuick', 'QtWebEngineWidgets', 'QtWebSockets', 'QtXml']

# Only folders that exist are bundled, so a missing one can never fail the build.
# memory/ and data/ are created at run time next to echo.exe; they are the person's, not ours.
datas = [(src, dst) for src, dst in (('VERSION', '.'), ('config', 'config'), ('lang', 'lang'), ('themes', 'themes'))
         if os.path.exists(src)]
binaries = []
hiddenimports = []
for package in ('providers', 'skills', 'mock', 'senses', 'core', 'ui'):
    hiddenimports += collect_submodules(package)


def optional(package):
    """Bundle a package if this machine has it; say so loudly if not (the feature is then off in the build)."""
    try:
        got = collect_all(package)
    except Exception as error:               # not installed, or a broken hook
        print('[echo.spec] WARNING: %s not bundled (%s)' % (package, error))
        return
    datas.extend(got[0]); binaries.extend(got[1]); hiddenimports.extend(got[2])


for package in ('cv2', 'mediapipe', 'vosk', 'sounddevice', 'pycaw', 'comtypes', 'soundcard'):
    optional(package)
# the WinRT projections are namespace packages under "winrt": collect_submodules finds all of them
try:
    hiddenimports += collect_submodules('winrt')
except Exception as error:
    print('[echo.spec] WARNING: winrt not bundled (%s)' % error)

a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['torch', 'torchvision', 'torchaudio', 'transformers', 'nltk', 'pytest', 'tkinter', 'pandas', 'scipy', 'IPython', 'openpyxl']
             + ['PySide6.' + name for name in QT_UNUSED],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='echo',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                       # UPX corrupts Qt and OpenCV DLLs often enough to not be worth the megabytes
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    # PyInstaller 6 puts everything in _internal\ by default. echo finds VERSION, lang, themes
    # and config next to echo.exe (and the installer, updater and identity package assume the
    # same), so keep the flat layout.
    contents_directory='.',
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name='echo',
)
