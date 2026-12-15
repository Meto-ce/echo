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

  Without the Windows SDK (makeappx, signtool, mt) it prints one line, exits 0 and changes
  nothing: the build carries on and setup.exe installs echo without the package. A real
  problem, such as the two manifests disagreeing, exits 1 and names the problem.

  If you rework the build, this script is the whole of the package step. build.bat only calls it.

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
  [switch]$NewCert
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$repo = Split-Path (Split-Path $here -Parent) -Parent
$dist = if ([System.IO.Path]::IsPathRooted($DistDir)) { $DistDir } else { Join-Path $repo $DistDir }
$exe = Join-Path $dist "echo\echo.exe"

function Find-SdkTool([string]$name, [string]$explicit) {
  if ($explicit) { if (Test-Path $explicit) { return $explicit } else { return $null } }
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

# -- the SDK, first: without it there is nothing to do and the build should not care -----
Write-Host "[identity] looking for the Windows SDK tools..."
$makeappxExe = Find-SdkTool "makeappx.exe" $MakeAppx
$signtoolExe = Find-SdkTool "signtool.exe" $SignTool
$mtExe = Find-SdkTool "mt.exe" $Mt
$missing = @()
if (-not $makeappxExe) { $missing += "makeappx.exe" }
if (-not $signtoolExe) { $missing += "signtool.exe" }
if (-not $mtExe) { $missing += "mt.exe" }
if ($missing.Count -gt 0) {
  Write-Host ("[identity] skipped: {0} not found, so the Windows SDK is not installed (or not in the usual place)." -f ($missing -join ", "))
  Write-Host "[identity] echo builds and runs without the package; it just will not read other apps' notifications."
  Write-Host "[identity] Install 'Windows SDK for Desktop C++ x64 apps' and build again to get the package."
  exit 0
}

# -- the built app has to be there -----------------------------------------------------
if (-not (Test-Path $exe)) {
  Write-Host "[identity] skipped: there is no $exe. The package points at that exe, so build echo first."
  exit 0
}

# -- version ---------------------------------------------------------------------------
if (-not $Version) {
  $versionFile = Join-Path $repo "VERSION"
  if (-not (Test-Path $versionFile)) { throw "No VERSION file at $versionFile and no -Version given." }
  $Version = (Get-Content $versionFile -Raw).Trim()
}
$pieces = @(($Version -split '[^0-9]+') | Where-Object { $_ -ne "" } | Select-Object -First 4)
if ($pieces.Count -eq 0) { throw "VERSION holds no number, so the package version cannot be made from it: '$Version'" }
$numbers = @($pieces | ForEach-Object { [int]$_ })
while ($numbers.Count -lt 4) { $numbers += 0 }
$packageVersion = $numbers -join "."
Write-Host "[identity] version $Version -> package version $packageVersion"

# -- the two manifests have to agree, or the package registers and echo gets nothing ---
$exeManifestPath = Join-Path $here "echo.exe.manifest"
if (-not (Test-Path $exeManifestPath)) { throw "No $exeManifestPath, so echo.exe could never get identity." }
[xml]$sxs = Get-Content $exeManifestPath -Raw
$msix = $sxs.assembly.msix
if (-not $msix) { throw "echo.exe.manifest has no <msix> element, so echo.exe could never get identity." }
$mismatch = @()
if ($msix.publisher -ne $Publisher) { $mismatch += "publisher: echo.exe.manifest says '$($msix.publisher)', this build says '$Publisher'" }
if ($msix.packageName -ne $PackageName) { $mismatch += "packageName: echo.exe.manifest says '$($msix.packageName)', this build says '$PackageName'" }
if ($msix.applicationId -ne $AppId) { $mismatch += "applicationId: echo.exe.manifest says '$($msix.applicationId)', this build says '$AppId'" }
if ($mismatch.Count -gt 0) {
  throw ("echo.exe.manifest and this package disagree, which is how you get a package that registers but gives echo no identity:" + ($mismatch | ForEach-Object { "`n  - $_" }) + "`nEdit echo.exe.manifest to match, then build again.")
}

# -- 1. put the identity manifest inside echo.exe -------------------------------------
& $mtExe -nologo -manifest $exeManifestPath "-outputresource:$exe;#1"
if ($LASTEXITCODE -ne 0) { throw "mt.exe failed with $LASTEXITCODE while embedding the manifest into $exe (is echo running?)" }
$readBack = Join-Path ([System.IO.Path]::GetTempPath()) "echo-manifest-check.xml"
& $mtExe -nologo "-inputresource:$exe;#1" "-out:$readBack"
if ($LASTEXITCODE -ne 0) { throw "mt.exe could not read the manifest back out of $exe" }
$embedded = Get-Content $readBack -Raw
Remove-Item $readBack -Force -ErrorAction SilentlyContinue
if ($embedded -notmatch "schemas-microsoft-com:msix\.v1") { throw "The manifest landed in $exe but without its <msix> element." }
Write-Host "[identity] echo.exe now carries the msix identity manifest"

# -- 2. stage and pack ---------------------------------------------------------------
$stage = Join-Path $dist "msix-stage"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Path $stage -Force | Out-Null
Copy-Item (Join-Path $here "Assets") (Join-Path $stage "Assets") -Recurse -Force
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

# -- 3. certificate ------------------------------------------------------------------
$pfx = Join-Path $dist "echo-identity.pfx"
$cer = Join-Path $dist "echo-identity.cer"
$passwordFile = Join-Path $dist "echo-identity-password.txt"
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
  if (-not $PfxPassword) { throw "The existing $pfx needs its password: pass -PfxPassword (or -NewCert to start over)." }
  if (-not (Test-Path $cer)) { Export-Certificate -Cert (Get-PfxCertificate -FilePath $pfx) -FilePath $cer | Out-Null }
}

# -- 4. pack and sign ----------------------------------------------------------------
$msixPath = Join-Path $dist "echo-identity.msix"
& $makeappxExe pack /o /d $stage /nv /p $msixPath
if ($LASTEXITCODE -ne 0) { throw "makeappx failed with $LASTEXITCODE. Its message above names the manifest line to fix." }
& $signtoolExe sign /fd SHA256 /f $pfx /p $PfxPassword $msixPath
if ($LASTEXITCODE -ne 0) { throw "signtool failed with $LASTEXITCODE" }
Remove-Item $stage -Recurse -Force

Write-Host "[identity] $msixPath"
Write-Host "[identity] setup.iss installs it and trusts $cer during setup."
exit 0
