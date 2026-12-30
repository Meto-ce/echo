; Build with Inno Setup 6, through the helper that reads VERSION:
;     py tools/build_setup.py
; or directly, naming the version yourself:
;     iscc /DAppVersion=2.31.1 setup.iss
; There is deliberately no default version: an installer must never be built
; with a number nobody chose.
#define AppName "echo"
#define AppPublisher "echo"
#ifndef AppVersion
  #error AppVersion is not set. Build with: py tools/build_setup.py
#endif

[Setup]
AppId={{6F6CB7BB-C815-4E78-9D87-A8D8E6B4A10F}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\echo
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=echo-Setup-{#AppVersion}
Compression=lzma
SolidCompression=yes
SetupIconFile=res\echo.ico
UninstallDisplayIcon={app}\echo.exe

[Files]
Source: "echo.exe"; DestDir: "{app}"
Source: "VERSION"; DestDir: "{app}"
Source: "LICENSE"; DestDir: "{app}"
Source: "python\*"; DestDir: "{app}\python"; Flags: recursesubdirs createallsubdirs
Source: "themes\*"; DestDir: "{app}\themes"; Flags: recursesubdirs createallsubdirs
Source: "skills\*"; DestDir: "{app}\skills"; Flags: recursesubdirs createallsubdirs
Source: "res\*"; DestDir: "{app}\res"; Flags: recursesubdirs createallsubdirs
Source: "tools\*"; DestDir: "{app}\tools"; Flags: recursesubdirs createallsubdirs
Source: "diagnose.cmd"; DestDir: "{app}"
Source: "run.cmd"; DestDir: "{app}"

[Icons]
Name: "{autostartmenu}\echo"; Filename: "{app}\echo.exe"

[Run]
Filename: "{app}\echo.exe"; Description: "Launch echo"; Flags: nowait postinstall skipifsilent
