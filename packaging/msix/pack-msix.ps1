<#
.SYNOPSIS
  Builds and signs echo's identity package, and puts the msix identity manifest inside the built echo.exe.

.DESCRIPTION
  Called by build.bat at the end of a normal build, before setup.exe is compiled. It writes
  next to the built app:

    dist\echo-identity.msix     the signed sparse package setup.iss installs
    dist\echo-identity.cer      the public certificate setup.iss trusts once
    dist\echo-identity.pfx      the private key used to sign it (never commit this)

  and embeds packaging\msix\echo.exe.manifest into dist\echo\echo.exe, which is what makes
  the running process belong to the package.

  Nothing has to be installed first. makeappx, signtool and mt come from the
  Microsoft.Windows.SDK.BuildTools NuGet package, which this script downloads once (about
  22 MB, no admin, no Windows SDK) into build\sdk-buildtools\ and reuses after that. A real
  Windows SDK installation is used if one is already there.

  Every failure ends the same way: one "[identity] skipped: ..." line, exit 0, and the build
  carries on to produce setup.exe without the package. echo then runs without identity and
  its notifications panel says so.

.EXAMPLE
  .\pack-msix.ps1
  .\pack-msix.ps1 -DistDir dist -NewCert          # a fresh certificate
#>
[CmdletBinding()]
param(
  [string]$DistDir = "dist",
  [string]$Version = "",
  [string]$Publisher = "CN=echo dev",
  [string]$PackageName = "Meto.echo",
  [string]$AppId = "echo",
  [string]$DisplayName = "echo",
  [string]$PfxPassword = "",
  [string]$MakeAppx = "",
  [string]$SignTool = "",
  [string]$Mt = "",
  [string]$BuildToolsVersion = "10.0.28000.3231",
  [switch]$NewCert
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$repo = Split-Path (Split-Path $here -Parent) -Parent
$dist = if ([System.IO.Path]::IsPathRooted($DistDir)) { $DistDir } else { Join-Path $repo $DistDir }
$exe = Join-Path $dist "echo\echo.exe"
$toolsRoot = Join-Path $repo (Join-Path "build" (Join-Path "sdk-buildtools" $BuildToolsVersion))
$nuget = "https://api.nuget.org/v3-flatcontainer/microsoft.windows.sdk.buildtools/{0}/microsoft.windows.sdk.buildtools.{0}.nupkg"

function Skip([string]$reason) {
  Write-Host "[identity] skipped: $reason"
  Write-Host "[identity] setup.exe is still built, and echo still runs; it just will not read other apps' notifications."
  exit 0
}

function Find-Tool([string]$name, [string]$folder) {
  if (-not $folder -or -not (Test-Path $folder)) { return $null }
  $hit = Get-ChildItem $folder -Recurse -Filter $name -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($hit) { return $hit.FullName }
  return $null
}

function Find-SystemTool([string]$name) {
  $onPath = Get-Command $name -ErrorAction SilentlyContinue
  if ($onPath) { return $onPath.Source }
  foreach ($root in @("$env:ProgramFiles\Windows Kits\10\bin", "${env:ProgramFiles(x86)}\Windows Kits\10\bin")) {
    if (-not (Test-Path $root)) { continue }
    foreach ($version in (Get-ChildItem $root -Directory -ErrorAction SilentlyContinue | Sort-Object Name -Descending)) {
      foreach ($arch in @("x64", "x86", "arm64")) {
        $candidate = Join-Path $version.FullName (Join-Path $arch $name)
        if (Test-Path $candidate) { return $candidate }
      }
    }
  }
  return $null
}

function Get-BuildTools {
  # Download the NuGet package once and keep only the x64 tools it carries.
  Write-Host "[identity] makeappx, signtool and mt are not installed; fetching Microsoft.Windows.SDK.BuildTools $BuildToolsVersion"
  Write-Host "[identity] from nuget.org once (about 22 MB). It stays in build\sdk-buildtools and is reused after that."
  New-Item -ItemType Directory -Path $toolsRoot -Force | Out-Null
  $nupkg = Join-Path $toolsRoot "buildtools.nupkg"
  try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }
  $ProgressPreference = "SilentlyContinue"                    # Invoke-WebRequest is very slow with a progress bar
  Invoke-WebRequest -Uri ($nuget -f $BuildToolsVersion) -OutFile $nupkg -UseBasicParsing
  Add-Type -AssemblyName System.IO.Compression.FileSystem -ErrorAction Stop
  $zip = [System.IO.Compression.ZipFile]::OpenRead($nupkg)
  try {
    foreach ($entry in $zip.Entries) {
      if ($entry.FullName -notmatch "^bin/[^/]+/x64/") { continue }
      $out = Join-Path $toolsRoot ($entry.FullName -replace "/", "\")
      $parent = Split-Path $out -Parent
      if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Path $parent -Force | Out-Null }
      if ($entry.Name) { [System.IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $out, $true) }
    }
  } finally { $zip.Dispose() }
  Remove-Item $nupkg -Force -ErrorAction SilentlyContinue
  return $toolsRoot
}

# -- the tools: explicit, then a previous download, then a real SDK, then NuGet ---------
$makeappxExe = $MakeAppx
$signtoolExe = $SignTool
$mtExe = $Mt
if (-not ($makeappxExe -and $signtoolExe -and $mtExe)) {
  foreach ($folder in @($toolsRoot, "")) {
    if (-not $makeappxExe) { $makeappxExe = if ($folder) { Find-Tool "makeappx.exe" $folder } else { Find-SystemTool "makeappx.exe" } }
    if (-not $signtoolExe) { $signtoolExe = if ($folder) { Find-Tool "signtool.exe" $folder } else { Find-SystemTool "signtool.exe" } }
    if (-not $mtExe) { $mtExe = if ($folder) { Find-Tool "mt.exe" $folder } else { Find-SystemTool "mt.exe" } }
  }
}
if (-not ($makeappxExe -and $signtoolExe -and $mtExe)) {
  try {
    [void](Get-BuildTools)
  } catch {
    Skip ("the Windows build tools could not be downloaded ({0}). The build works offline once build\sdk-buildtools is filled, or with a real Windows SDK installed." -f $_.Exception.Message)
  }
  if (-not $makeappxExe) { $makeappxExe = Find-Tool "makeappx.exe" $toolsRoot }
  if (-not $signtoolExe) { $signtoolExe = Find-Tool "signtool.exe" $toolsRoot }
  if (-not $mtExe) { $mtExe = Find-Tool "mt.exe" $toolsRoot }
}
$missing = @()
if (-not $makeappxExe) { $missing += "makeappx.exe" }
if (-not $signtoolExe) { $missing += "signtool.exe" }
if (-not $mtExe) { $missing += "mt.exe" }
if ($missing.Count -gt 0) { Skip ("{0} could not be found or downloaded." -f ($missing -join ", ")) }
Write-Host "[identity] tools: $makeappxExe"

# -- the built app has to be there -----------------------------------------------------
if (-not (Test-Path $exe)) { Skip "there is no $exe. The package points at that exe, so build echo first." }

# -- version ---------------------------------------------------------------------------
if (-not $Version) {
  $versionFile = Join-Path $repo "VERSION"
  if (-not (Test-Path $versionFile)) { Skip "there is no VERSION file at $versionFile, so the package version cannot be made." }
  $Version = (Get-Content $versionFile -Raw).Trim()
}
$pieces = @(($Version -split '[^0-9]+') | Where-Object { $_ -ne "" } | Select-Object -First 4)
if ($pieces.Count -eq 0) { Skip "VERSION holds no number, so the package version cannot be made from it: '$Version'" }
$numbers = @($pieces | ForEach-Object { [int]$_ })
while ($numbers.Count -lt 4) { $numbers += 0 }
$packageVersion = $numbers -join "."
Write-Host "[identity] version $Version -> package version $packageVersion"

# -- the two manifests have to agree, or the package registers and echo gets nothing ---
$exeManifestPath = Join-Path $here "echo.exe.manifest"
if (-not (Test-Path $exeManifestPath)) { Skip "packaging\msix\echo.exe.manifest is missing." }
[xml]$sxs = Get-Content $exeManifestPath -Raw
$msix = $sxs.assembly.msix
if (-not $msix) { Skip "echo.exe.manifest has no <msix> element, so echo.exe could never get identity." }
$mismatch = @()
if ($msix.publisher -ne $Publisher) { $mismatch += "publisher: echo.exe.manifest says '$($msix.publisher)', this build says '$Publisher'" }
if ($msix.packageName -ne $PackageName) { $mismatch += "packageName: echo.exe.manifest says '$($msix.packageName)', this build says '$PackageName'" }
if ($msix.applicationId -ne $AppId) { $mismatch += "applicationId: echo.exe.manifest says '$($msix.applicationId)', this build says '$AppId'" }
if ($mismatch.Count -gt 0) {
  Skip ("echo.exe.manifest and this package disagree, which is how you get a package that registers but gives echo no identity: " + ($mismatch -join "; ") + ". Edit echo.exe.manifest to match.")
}

# -- 1. put the identity manifest inside echo.exe -------------------------------------
try {
  & $mtExe -nologo -manifest $exeManifestPath "-outputresource:$exe;#1"
  if ($LASTEXITCODE -ne 0) { throw "mt.exe returned $LASTEXITCODE (is echo running from that folder?)" }
  $readBack = Join-Path ([System.IO.Path]::GetTempPath()) "echo-manifest-check.xml"
  & $mtExe -nologo "-inputresource:$exe;#1" "-out:$readBack"
  if ($LASTEXITCODE -ne 0) { throw "mt.exe could not read the manifest back out of $exe" }
  $embedded = Get-Content $readBack -Raw
  Remove-Item $readBack -Force -ErrorAction SilentlyContinue
  if ($embedded -notmatch "schemas-microsoft-com:msix\.v1") { throw "the manifest landed in $exe but without its <msix> element" }
} catch {
  Skip ("the manifest could not be embedded into echo.exe ({0})." -f $_.Exception.Message)
}
Write-Host "[identity] echo.exe now carries the msix identity manifest"

# -- 2. stage and pack ---------------------------------------------------------------
try {
  $stage = Join-Path $dist "msix-stage"
  if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
  New-Item -ItemType Directory -Path $stage -Force | Out-Null
  $assets = Join-Path $here "Assets"
  if (Test-Path $assets) { Copy-Item $assets (Join-Path $stage "Assets") -Recurse -Force }
  else { Write-Host "[identity] note: packaging\msix\Assets is missing, so the package ships without its logos (they are never shown)." }
  $manifest = Get-Content (Join-Path $here "AppxManifest.xml") -Raw
  $manifest = $manifest.Replace("{{NAME}}", $PackageName)
  $manifest = $manifest.Replace("{{APPID}}", $AppId)
  $manifest = $manifest.Replace("{{PUBLISHER}}", $Publisher)
  $manifest = $manifest.Replace("{{VERSION}}", $packageVersion)
  $manifest = $manifest.Replace("{{DISPLAY}}", $DisplayName)
  $stagedManifest = Join-Path $stage "AppxManifest.xml"
  $noBom = New-Object System.Text.UTF8Encoding($false)          # makeappx is happiest without a BOM
  [System.IO.File]::WriteAllText($stagedManifest, $manifest, $noBom)
  [xml]$check = Get-Content $stagedManifest -Raw                 # fail here, not inside makeappx
  if ($check.Package.Identity.Name -ne $PackageName) { throw "the filled-in manifest did not keep the package name" }
} catch {
  Skip ("the package manifest could not be prepared ({0})." -f $_.Exception.Message)
}

# -- 3. certificate ------------------------------------------------------------------
$pfx = Join-Path $dist "echo-identity.pfx"
$cer = Join-Path $dist "echo-identity.cer"
$passwordFile = Join-Path $dist "echo-identity-password.txt"
try {
  if ($NewCert -and (Test-Path $pfx)) { Remove-Item $pfx, $cer, $passwordFile -Force -ErrorAction SilentlyContinue }
  if (-not (Test-Path $pfx)) {
    if (-not $PfxPassword) {
      $bytes = New-Object byte[] 18
      [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
      $PfxPassword = [Convert]::ToBase64String($bytes)
      Set-Content -Path $passwordFile -Value $PfxPassword -Encoding ASCII
    }
    Write-Host "[identity] creating a self-signed certificate for $Publisher"
    $cert = New-SelfSignedCertificate -Type Custom -Subject $Publisher -KeyUsage DigitalSignature -FriendlyName "echo identity package" -CertStoreLocation "Cert:\CurrentUser\My" -KeyExportPolicy Exportable -NotAfter (Get-Date).AddYears(5) -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3", "2.5.29.19={text}")
    $secure = ConvertTo-SecureString -String $PfxPassword -Force -AsPlainText
    Export-PfxCertificate -Cert $cert -FilePath $pfx -Password $secure | Out-Null
    Export-Certificate -Cert $cert -FilePath $cer | Out-Null
  } else {
    Write-Host "[identity] reusing $pfx"
    if (-not $PfxPassword -and (Test-Path $passwordFile)) { $PfxPassword = (Get-Content $passwordFile -Raw).Trim() }
    if (-not $PfxPassword) { throw "the existing $pfx needs its password: pass -PfxPassword, or -NewCert to start over" }
    if (-not (Test-Path $cer)) { Export-Certificate -Cert (Get-PfxCertificate -FilePath $pfx) -FilePath $cer | Out-Null }
  }
} catch {
  Skip ("the signing certificate could not be made ({0})." -f $_.Exception.Message)
}

# -- 4. pack and sign ----------------------------------------------------------------
$msixPath = Join-Path $dist "echo-identity.msix"
try {
  & $makeappxExe pack /o /d $stage /nv /p $msixPath
  if ($LASTEXITCODE -ne 0) { throw "makeappx returned $LASTEXITCODE. Its message above names the manifest line to fix." }
  & $signtoolExe sign /fd SHA256 /f $pfx /p $PfxPassword $msixPath
  if ($LASTEXITCODE -ne 0) { throw "signtool returned $LASTEXITCODE, so the package is not signed and Windows would refuse it." }
} catch {
  Remove-Item $msixPath -Force -ErrorAction SilentlyContinue
  Skip ("the package could not be built ({0})." -f $_.Exception.Message)
} finally {
  Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Host "[identity] $msixPath"
Write-Host "[identity] setup.iss installs it and trusts $cer during setup."
exit 0
