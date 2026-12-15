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
; echo installs for the person who runs it, into %LOCALAPPDATA%\Programs\echo, so it can edit
; its own files (skills, themes, config) and update itself with no UAC prompt. {autopf} is
; {commonpf} in an admin install and {userpf} (={localappdata}\Programs) in this one.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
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
; ===== echo identity package (sparse MSIX) - start =====
; dist\echo-identity.msix and dist\echo-identity.cer are written by build.bat. When they
; are not there (no Windows SDK on the build machine, or an older build) skipifsourcedoesntexist
; keeps setup.exe working exactly as it did before.
Source: "dist\echo-identity.msix"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
Source: "dist\echo-identity.cer"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist
; ===== echo identity package (sparse MSIX) - end =====

; Nothing to grant: a per-user install is owned by the person running it, so skills, themes,
; config, data and memory are all writable without any permissions line. core/paths.py still
; moves the person's files to %LOCALAPPDATA%\echo if this folder ever refuses writes.

[Icons]
Name: "{autoprograms}\echo"; Filename: "{app}\echo.exe"
Name: "{autodesktop}\echo"; Filename: "{app}\echo.exe"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "echo"; ValueData: """{app}\echo.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\model_downloader.exe"; Parameters: "--root ""{app}"" --face"; Description: "Downloading the face-tracking model"; Flags: runhidden waituntilterminated; Tasks: download_face
Filename: "{app}\model_downloader.exe"; Parameters: "--root ""{app}"" --vosk"; Description: "Downloading the Arabic speech model"; Flags: runhidden waituntilterminated; Tasks: download_vosk
; ===== echo identity package (sparse MSIX) - start =====
; Trust the certificate in this person's store, drop any earlier registration, then register
; the package against {app}. A per-user install needs no elevation for any of it. Check:
; skips this when the build produced no package.
Filename: "powershell.exe"; Parameters: "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -Command ""Import-Certificate -FilePath '{app}\echo-identity.cer' -CertStoreLocation Cert:\CurrentUser\TrustedPeople | Out-Null; Get-AppxPackage Meto.echo | Remove-AppxPackage -ErrorAction SilentlyContinue; Add-AppxPackage -Path '{app}\echo-identity.msix' -ExternalLocation '{app}'"""; Flags: runhidden waituntilterminated; StatusMsg: "Registering echo with Windows"; Check: IdentityPackagePresent
; ===== echo identity package (sparse MSIX) - end =====

[UninstallRun]
; ===== echo identity package (sparse MSIX) - start =====
; Unregistering only touches the package. echo's files, shortcuts and settings go away
; the way they always did.
Filename: "powershell.exe"; Parameters: "-NoProfile -NonInteractive -ExecutionPolicy Bypass -WindowStyle Hidden -Command ""Get-AppxPackage Meto.echo | Remove-AppxPackage -ErrorAction SilentlyContinue"""; Flags: runhidden waituntilterminated; RunOnceId: "echoIdentityPackage"
; ===== echo identity package (sparse MSIX) - end =====

[Code]
// ===== one copy only - start =====
// An older echo installed by an admin-mode setup.exe lives in Program Files and has its own
// uninstall entry. This one installs per-user, so it would quietly become a second copy.
function InitializeSetup(): Boolean;
begin
  Result := True;
  if RegKeyExists(HKLM32, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\echo_is1') or
     RegKeyExists(HKLM64, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\echo_is1') then
  begin
    MsgBox('An older echo is installed for all users in Program Files.' + #13#10 +
           'Uninstall it from Windows Settings first, then run this setup again.' + #13#10 +
           'This version installs into your own folder so it can update itself.',
           mbInformation, MB_OK);
    Result := False;
  end;
end;
// ===== one copy only - end =====

// ===== echo identity package (sparse MSIX) - start =====
// One question only: did the build produce a package to install?
function IdentityPackagePresent: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\echo-identity.msix'));
end;
// ===== echo identity package (sparse MSIX) - end =====
