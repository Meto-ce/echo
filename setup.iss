#define AppName "echo"
; the version lives in one place: the VERSION file next to this script
#define VerFile FileOpen(AddBackslash(SourcePath) + "VERSION")
#define AppVersion Trim(FileRead(VerFile))
#expr FileClose(VerFile)
#undef VerFile

[Setup]
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=echo
DefaultDirName={autopf}\echo
DefaultGroupName=echo
OutputDir=.
OutputBaseFilename=setup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=admin
UninstallDisplayIcon={app}\echo.exe
DisableProgramGroupPage=yes
WizardStyle=modern

[Tasks]
Name: "startup"; Description: "Open echo automatically when Windows starts"; GroupDescription: "Startup:"
Name: "download_face"; Description: "Download the face-tracking model (about 4 MB)"; GroupDescription: "Optional models:"; Flags: unchecked
Name: "download_vosk"; Description: "Download the Arabic offline speech model"; GroupDescription: "Optional models:"; Flags: unchecked

[Files]
Source: "dist\echo\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "dist\model_downloader.exe"; DestDir: "{app}"; Flags: ignoreversion
; the skills are plain Python next to echo.exe, so they can be read, edited and
; added to after installation; the app loads this folder before the packed copy
Source: "skills\*.py"; DestDir: "{app}\skills"; Flags: ignoreversion

[Dirs]
; editable without an admin prompt, even though echo itself is installed in
; Program Files
Name: "{app}\skills"; Permissions: users-modify

[Icons]
Name: "{autoprograms}\echo"; Filename: "{app}\echo.exe"
Name: "{autodesktop}\echo"; Filename: "{app}\echo.exe"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "echo"; ValueData: """{app}\echo.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\model_downloader.exe"; Parameters: "--root ""{app}"" --face"; Description: "Downloading the face-tracking model"; Flags: runhidden waituntilterminated; Tasks: download_face
Filename: "{app}\model_downloader.exe"; Parameters: "--root ""{app}"" --vosk"; Description: "Downloading the Arabic speech model"; Flags: runhidden waituntilterminated; Tasks: download_vosk
