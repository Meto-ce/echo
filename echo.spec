# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.hooks import collect_all

# echo imports QtCore, QtGui and QtWidgets and nothing else from Qt, so the rest
# of the wheel is left out instead of collected: QtWebEngine alone is over 100 MB
# and would land in every installer for a notch that never opens a web view.
QT_UNUSED = ['Qt3DAnimation', 'Qt3DCore', 'Qt3DExtras', 'Qt3DInput', 'Qt3DLogic', 'Qt3DRender', 'QtBluetooth', 'QtCharts', 'QtConcurrent', 'QtDataVisualization', 'QtDBus', 'QtDesigner', 'QtGraphs', 'QtGraphsWidgets', 'QtHelp', 'QtHttpServer', 'QtLocation', 'QtMultimedia', 'QtMultimediaWidgets', 'QtNetwork', 'QtNetworkAuth', 'QtNfc', 'QtOpenGL', 'QtOpenGLWidgets', 'QtPdf', 'QtPdfWidgets', 'QtPositioning', 'QtPrintSupport', 'QtQml', 'QtQuick', 'QtQuick3D', 'QtQuickControls2', 'QtQuickTest', 'QtQuickWidgets', 'QtRemoteObjects', 'QtScxml', 'QtSensors', 'QtSerialBus', 'QtSerialPort', 'QtSpatialAudio', 'QtSql', 'QtStateMachine', 'QtSvg', 'QtSvgWidgets', 'QtTest', 'QtTextToSpeech', 'QtUiTools', 'QtWebChannel', 'QtWebEngineCore', 'QtWebEngineQuick', 'QtWebEngineWidgets', 'QtWebSockets', 'QtXml']

# The models are fetched on the machine that runs echo (model_downloader.exe or
# Settings -> Voice & camera), never shipped. skills/ is copied next to echo.exe
# by setup.iss as plain .py files so they stay editable.
datas = [('VERSION', '.'), ('config', 'config'), ('lang', 'lang'), ('themes', 'themes'),
         ('memory', 'memory'), ('data', 'data')]
binaries = []
hiddenimports = []
hiddenimports += collect_submodules('providers')
hiddenimports += collect_submodules('skills')
hiddenimports += collect_submodules('mock')
tmp_ret = collect_all('cv2')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('mediapipe')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('vosk')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('sounddevice')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['main.py'],
    pathex=['.'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['torch', 'torchvision', 'torchaudio', 'transformers', 'nltk']
             + ['PySide6.' + name for name in QT_UNUSED],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# PyInstaller writes this manifest into the exe itself while it builds it. Doing it
# afterwards with mt.exe corrupts a PyInstaller exe (it fails to start with "ordinal
# could not be located"), so the manifest belongs here and nowhere else.
import os
MANIFEST = os.path.join(SPECPATH, 'packaging', 'msix', 'echo.exe.manifest')

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='echo',
    manifest=MANIFEST,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='echo',
)
