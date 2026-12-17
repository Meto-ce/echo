#define AppName "echo"
; the version lives in one place: the VERSION file next to this script
#define VerFile FileOpen(AddBackslash(SourcePath) + "VERSION")
#define AppVersion Trim(FileRead(VerFile))
#expr FileClose(VerFile)
#undef VerFile

[Setup]
; a fixed id is what lets a new setup.exe upgrade the installed echo instead of installing beside it
AppId={{7B1C0F5E-5C1D-4E8B-9A57-0E4C4C8E3A10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=echo
; per user, no UAC: echo goes into %LOCALAPPDATA%\Programs\echo, which is the folder
; the person can write to. That is why echo can keep its settings, memory, models and
; imported skills next to echo.exe without a single permission fix-up.
DefaultDirName={localappdata}\Programs\echo
DefaultGroupName=echo
PrivilegesRequired=lowest
OutputDir=.
OutputBaseFilename=setup
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
VersionInfoVersion={#AppVersion}
UninstallDisplayIcon={app}\echo.exe
DisableProgramGroupPage=yes
WizardStyle=modern

[Tasks]
Name: "startup"; Description: "Open echo automatically when Windows starts"; GroupDescription: "Startup:"
Name: "download_face"; Description: "Download the face-tracking model (about 4 MB)"; GroupDescription: "Optional models:"; Flags: unchecked
Name: "download_vosk"; Description: "Download the Arabic offline speech model"; GroupDescription: "Optional models:"; Flags: unchecked

[Files]
; settings.json is the person's: installed once, never overwritten by an update, never removed
Source: "dist\echo\*"; DestDir: "{app}"; Excludes: "config\settings.json"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "dist\echo\config\settings.json"; DestDir: "{app}\config"; Flags: onlyifdoesntexist uninsneveruninstall skipifsourcedoesntexist
Source: "dist\model_downloader.exe"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
; the skills are plain Python next to echo.exe, so they can be read, edited and
; added to after installation; the app loads this folder before the packed copy
Source: "skills\*.py"; DestDir: "{app}\skills"; Flags: ignoreversion
; ===== echo identity package (sparse MSIX) - start =====
; dist\echo-identity.msix and dist\echo-identity.cer are written by build.bat. When they
; are not there (no Windows SDK on the build machine, or an older build) skipifsourcedoesntexist
; keeps setup.exe working exactly as it did before.
Source: "dist\echo-identity.msix"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "dist\echo-identity.cer"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
; ===== echo identity package (sparse MSIX) - end =====

[Icons]
Name: "{userprograms}\echo"; Filename: "{app}\echo.exe"
Name: "{userdesktop}\echo"; Filename: "{app}\echo.exe"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "echo"; ValueData: """{app}\echo.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\model_downloader.exe"; Parameters: "--root ""{app}"" --face"; Description: "Downloading the face-tracking model"; Flags: runhidden waituntilterminated; Tasks: download_face; Check: ModelDownloaderPresent
Filename: "{app}\model_downloader.exe"; Parameters: "--root ""{app}"" --vosk"; Description: "Downloading the Arabic speech model"; Flags: runhidden waituntilterminated; Tasks: download_vosk; Check: ModelDownloaderPresent
; ===== echo identity package (sparse MSIX) - start =====
; Trust the certificate for this user only, drop any earlier registration, then register
; the package against {app}. No elevation: everything here is in the current user's own
; stores, which is what a per-user install is allowed to touch.
Filename: "powershell.exe"; Parameters: "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -Command ""Import-Certificate -FilePath '{app}\echo-identity.cer' -CertStoreLocation Cert:\CurrentUser\TrustedPeople | Out-Null; Get-AppxPackage Meto.echo | Remove-AppxPackage -ErrorAction SilentlyContinue; Add-AppxPackage -Path '{app}\echo-identity.msix' -ExternalLocation '{app}'"""; Flags: runhidden waituntilterminated; StatusMsg: "Registering echo with Windows"; Check: IdentityPackagePresent
; ===== echo identity package (sparse MSIX) - end =====

Filename: "{app}\echo.exe"; Description: "Start echo now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; ===== echo identity package (sparse MSIX) - start =====
; Unregistering only touches the package. echo's files, shortcuts and settings go away
; the way they always did.
Filename: "powershell.exe"; Parameters: "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -Command ""Get-AppxPackage Meto.echo | Remove-AppxPackage -ErrorAction SilentlyContinue"""; Flags: runhidden waituntilterminated; RunOnceId: "echoIdentityPackage"
; ===== echo identity package (sparse MSIX) - end =====

[Code]
// ===== echo identity package (sparse MSIX) - start =====
// One question only: did the build produce a package to install?
function IdentityPackagePresent: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\echo-identity.msix'));
end;
// ===== echo identity package (sparse MSIX) - end =====

function ModelDownloaderPresent: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\model_downloader.exe'));
end;

// echo used to install for every user, into Program Files. This setup installs for one
// person, in their own folder, and two copies would fight over the same shortcuts and the
// same package name. So: if an all-users copy is here, stop and say so plainly.
function OldAllUsersInstall: String;
var
  location: String;
begin
  Result := '';
  if RegQueryStringValue(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{7B1C0F5E-5C1D-4E8B-9A57-0E4C4C8E3A10}_is1',
                         'InstallLocation', location) then
    Result := location;
  if (Result = '') and FileExists(ExpandConstant('{commonpf}\echo\echo.exe')) then
    Result := ExpandConstant('{commonpf}\echo');
end;

function InitializeSetup: Boolean;
var
  old: String;
begin
  old := OldAllUsersInstall;
  if (old <> '') and (CompareText(old, ExpandConstant('{localappdata}\Programs\echo')) <> 0) then
  begin
    MsgBox('echo is already installed for every user on this PC:' + #13#10 + old + #13#10#13#10 +
           'This setup installs echo for you alone, in your own folder, and two copies would fight over the same shortcuts.'
           + #13#10#13#10 +
           'Open Settings > Apps > echo and uninstall the old copy, then run this setup again.',
           mbError, MB_OK);
    Result := False;
    exit;
  end;
  Result := True;
end;
