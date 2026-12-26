; Build with Inno Setup 6: iscc setup.iss
#define AppName "Echo Notch"
#define AppVersion "2.9.0"
#define AppPublisher "Echo Notch"

[Setup]
AppId={{6F6CB7BB-C815-4E78-9D87-A8D8E6B4A10F}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\Echo Notch
DisableProgramGroupPage=yes
OutputDir=dist
OutputBaseFilename=EchoNotch-Setup-2.9.0
Compression=lzma
SolidCompression=yes
SetupIconFile=res\echo.ico
UninstallDisplayIcon={app}\EchoNotch.exe

[Files]
Source: "EchoNotch.exe"; DestDir: "{app}"
Source: "VERSION"; DestDir: "{app}"
Source: "python\*"; DestDir: "{app}\python"; Flags: recursesubdirs createallsubdirs
Source: "themes\*"; DestDir: "{app}\themes"; Flags: recursesubdirs createallsubdirs
Source: "skills\*"; DestDir: "{app}\skills"; Flags: recursesubdirs createallsubdirs
Source: "res\*"; DestDir: "{app}\res"; Flags: recursesubdirs createallsubdirs
Source: "tools\*"; DestDir: "{app}\tools"; Flags: recursesubdirs createallsubdirs
Source: "diagnose.cmd"; DestDir: "{app}"
Source: "run.cmd"; DestDir: "{app}"

[Icons]
Name: "{autostartmenu}\Echo Notch"; Filename: "{app}\EchoNotch.exe"

[Run]
Filename: "{app}\EchoNotch.exe"; Description: "Launch Echo Notch"; Flags: nowait postinstall skipifsilent
