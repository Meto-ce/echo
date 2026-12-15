"""Package identity: what the process has, and the two manifests that have to agree."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from senses import notifications as wn

MSIX = Path(__file__).resolve().parents[1] / "packaging" / "msix"
APPX = "{http://schemas.microsoft.com/appx/manifest/foundation/windows10}"
UAP3 = "{http://schemas.microsoft.com/appx/manifest/uap/windows10/3}"
UAP10 = "{http://schemas.microsoft.com/appx/manifest/uap/windows10/10}"
DESKTOP = "{http://schemas.microsoft.com/appx/manifest/desktop/windows10}"
SXS = "{urn:schemas-microsoft-com:msix.v1}"


# -- what the process has -------------------------------------------------------------
def test_no_package_identity_off_windows():
    assert wn.package_identity() == ""


def test_the_report_says_what_is_missing_here(monkeypatch):
    monkeypatch.setattr(wn.sys, "platform", "linux")
    lines = wn.identity_report()
    assert lines[0] == "platform: linux"
    assert "package identity: none" in lines
    assert "error: not Windows" in lines


def test_the_probe_never_asks_for_permission(monkeypatch):
    """--identity is a diagnostic: it must not pop the Windows prompt again, and it never raises."""
    facts = wn.probe()                                   # whatever this machine is, it answers
    assert isinstance(facts, dict) and facts["count"] == 0
    monkeypatch.setattr(wn.sys, "platform", "linux")
    facts = wn.probe()
    assert facts["error"] == "not Windows" and facts["access"] == "unknown"


def test_the_identity_file_is_left_next_to_the_notifications(tmp_path):
    bus, center = None, None
    from core.bus import Bus
    from core.notify import NotificationCenter
    center = NotificationCenter(Bus(), tmp_path / "data" / "notifications.json")
    listener = wn.WindowsNotifications(center)
    listener.identity = ""
    listener._save_identity()
    written = (tmp_path / "data" / "identity.txt").read_text(encoding="utf-8")
    assert "package identity: none" in written and "platform:" in written


def test_a_silent_listener_without_identity_says_why():
    from core.bus import Bus
    from core.notify import NotificationCenter
    listener = wn.WindowsNotifications(NotificationCenter(Bus(), Path("/tmp/echo-notes-identity/n.json")))
    listener.state = wn.QUIET
    listener.identity = ""
    assert listener.status_line() == wn.MESSAGES[wn.NO_IDENTITY]
    listener.identity = "Meto.echo_2.3.0.0_neutral__abc123"
    assert listener.status_line() == wn.MESSAGES[wn.QUIET]


# -- the package manifest -------------------------------------------------------------
@pytest.fixture(scope="module")
def appx():
    return ET.parse(MSIX / "AppxManifest.xml").getroot()


def test_the_package_reuses_the_install_folder(appx):
    props = appx.find(f"{APPX}Properties")
    assert props.find(f"{UAP10}AllowExternalContent").text.strip() == "true"
    app = appx.find(f"{APPX}Applications/{APPX}Application")
    assert app.get("Executable") == "echo.exe"
    assert app.get(f"{UAP10}TrustLevel") == "mediumIL"
    assert app.get(f"{UAP10}RuntimeBehavior") == "win32App"


def test_the_package_asks_for_the_notification_listener(appx):
    names = {(c.tag, c.get("Name")) for c in appx.iter() if c.tag.endswith("Capability")}
    assert (f"{UAP3}Capability", "userNotificationListener") in names
    assert (f"{APPX}Capabilities", None) not in names
    assert (f"{APPX.replace('foundation/windows10', 'foundation/windows10/restrictedcapabilities')}Capability",
            "runFullTrust") in names


def test_the_package_is_hidden_from_the_app_list(appx):
    visual = appx.find(f".//{APPX.replace('foundation/windows10', 'uap/windows10')}VisualElements")
    assert visual is not None and visual.get("AppListEntry") == "none"


def test_the_package_targets_windows_10_2004_or_newer(appx):
    family = appx.find(f"{APPX}Dependencies/{APPX}TargetDeviceFamily")
    assert family.get("Name") == "Windows.Desktop"
    assert [int(part) for part in family.get("MinVersion").split(".")] >= [10, 0, 19041, 0]


def test_pyinstaller_writes_the_manifest_itself():
    spec = (REPO / "echo.spec").read_text(encoding="utf-8")
    assert "manifest=MANIFEST" in spec
    assert "packaging" in spec and "echo.exe.manifest" in spec
    bat = (REPO / "build.bat").read_text(encoding="utf-8")
    assert 'set "ECHO_MANIFEST=--manifest ""packaging\\msix\\echo.exe.manifest"""' in bat
    assert "%ECHO_MANIFEST%" in bat                           # and it is what PyInstaller is given


def test_nothing_in_the_repo_runs_mt_exe_against_the_built_app():
    for name in ("build.bat", "echo.spec", "packaging/msix/pack-msix.ps1"):
        text = (REPO / name).read_text(encoding="utf-8")
        assert "outputresource" not in text, name


def test_the_installer_installs_per_user_into_localappdata_programs():
    r"""A per-user install is the point: echo owns its own folder, so it can update itself and edit
    its skills, themes and config with no UAC prompt. {autopf} is {userpf} = %LOCALAPPDATA%\Programs
    when the install is per-user, so the same line still names the right folder."""
    iss = (REPO / "setup.iss").read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in iss
    assert "DefaultDirName={autopf}\\echo" in iss
    assert "ArchitecturesAllowed=x64compatible" in iss


def test_the_execution_alias_is_declared_the_way_the_schema_wants(appx):
    extension = appx.find(f".//{UAP3}Extension[@Category='windows.appExecutionAlias']")
    assert extension is not None and extension.get("Executable") == "echo.exe"
    assert extension.get("EntryPoint") == "Windows.FullTrustApplication"
    alias = extension.find(f"{UAP3}AppExecutionAlias/{DESKTOP}ExecutionAlias")
    assert alias is not None and alias.get("Alias") == "echo.exe"


def test_the_placeholders_are_all_there_for_the_script_to_fill(appx):
    raw = (MSIX / "AppxManifest.xml").read_text(encoding="utf-8")
    for placeholder in ("{{NAME}}", "{{APPID}}", "{{PUBLISHER}}", "{{VERSION}}", "{{DISPLAY}}"):
        assert placeholder in raw
    identity = appx.find(f"{APPX}Identity")
    assert identity.get("Name") == "{{NAME}}" and identity.get("Version") == "{{VERSION}}"
    assert identity.get("ProcessorArchitecture") == "neutral"


# -- the manifest inside echo.exe ------------------------------------------------------
def test_the_exe_manifest_carries_the_msix_identity():
    root = ET.parse(MSIX / "echo.exe.manifest").getroot()
    msix = root.find(f"{SXS}msix")
    assert msix is not None
    assert msix.get("publisher") == "CN=echo dev"
    assert msix.get("packageName") == "Meto.echo"
    assert msix.get("applicationId") == "echo"
    assert root.find("{urn:schemas-microsoft-com:asm.v3}trustInfo") is not None      # asInvoker stays


def test_the_exe_manifest_matches_the_script_defaults():
    """0x80073D54 is what a mismatch looks like: the package registers and echo gets nothing."""
    script = (MSIX / "pack-msix.ps1").read_text(encoding="utf-8")
    root = ET.parse(MSIX / "echo.exe.manifest").getroot().find(f"{SXS}msix")
    for attribute, default in (("publisher", "[string]$Publisher = "), ("packageName", "[string]$PackageName = "),
                               ("applicationId", "[string]$AppId = ")):
        line = next(l for l in script.splitlines() if l.strip().startswith(default))
        assert f'"{root.get(attribute)}"' in line


# -- the build and the installer, as one flow ------------------------------------------
REPO = Path(__file__).resolve().parents[1]


def test_the_build_packs_and_signs_without_touching_the_exe():
    """mt.exe on a PyInstaller exe leaves it unable to start (ordinal not found), so it is gone."""
    script = (MSIX / "pack-msix.ps1").read_text(encoding="utf-8")
    assert "mt.exe" not in script and "outputresource" not in script
    assert "ReadAllBytes($exe)" in script                    # it only reads the exe back
    assert "urn:schemas-microsoft-com:msix.v1" in script     # looking for the embedded manifest
    assert "pack /o /d $stage /nv /p" in script              # /nv is required for external content
    assert "sign /fd SHA256 /f $pfx /p $PfxPassword" in script
    assert "New-SelfSignedCertificate" in script and "Export-Certificate" in script
    assert r'Join-Path $dist "echo\echo.exe"' in script      # it packages the app that was just built


def test_the_tools_fetch_themselves_from_nuget():
    """Nothing may have to be installed by hand: the three tools come from a NuGet package."""
    script = (MSIX / "pack-msix.ps1").read_text(encoding="utf-8")
    assert "api.nuget.org/v3-flatcontainer/microsoft.windows.sdk.buildtools/" in script
    assert "Microsoft.Windows.SDK.BuildTools" in script and "10.0.28000.3231" in script
    assert "Invoke-WebRequest" in script and "sdk-buildtools" in script
    assert "^bin/[^/]+/x64/" in script                       # only the x64 tools are kept
    assert script.count("Skip (") + script.count('Skip "') >= 6   # every failure path ends in a skip


def test_nothing_in_the_package_step_can_stop_the_build():
    script = (MSIX / "pack-msix.ps1").read_text(encoding="utf-8")
    assert "exit 0" in script                                # skipped is not a failure
    assert script.count("} catch {") >= 5                    # the four stages and the download
    assert script.count("Skip (") >= 6                       # every failure becomes a skip line
    wrapped = [chunk for chunk in script.split("} catch {")[1:] if "Skip (" in chunk[:200]]
    assert len(wrapped) >= 5                                 # four stages plus the download
    bat = (REPO / "build.bat").read_text(encoding="utf-8")
    assert 'if defined ECHO_SKIP_IDENTITY' in bat
    assert 'if not exist "data" mkdir "data"' in bat         # PyInstaller fails on a missing folder
    assert 'if not exist "memory" mkdir "memory"' in bat


def test_the_build_says_what_is_missing_before_it_starts_working():
    bat = (REPO / "build.bat").read_text(encoding="utf-8")
    assert 'if not exist "VERSION"' in bat
    assert "pip could not install the requirements" in bat
    assert "PyInstaller could not build echo.exe" in bat


def test_the_build_calls_it_once_before_the_installer_is_compiled():
    bat = (REPO / "build.bat").read_text(encoding="utf-8")
    assert bat.count("===== echo identity package (sparse MSIX) - start =====") == 1
    assert bat.count("===== echo identity package (sparse MSIX) - end =====") == 1
    call = bat.index('pack-msix.ps1" -DistDir "dist"')
    assert bat.index('set "ISCC="') > call                   # the package exists before setup.exe is built
    assert "if errorlevel 1 (" in bat[call:call + 200]       # a failure warns, it does not kill the build


def test_the_installer_installs_the_package_itself():
    iss = (REPO / "setup.iss").read_text(encoding="utf-8")
    assert iss.count("===== echo identity package (sparse MSIX) - start =====") == 4      # files, run, uninstall, code
    assert r'Source: "dist\echo-identity.msix"' in iss and r'Source: "dist\echo-identity.cer"' in iss
    assert "skipifsourcedoesntexist" in iss                  # a build without the package still installs
    assert "Import-Certificate" in iss and "Cert:\\CurrentUser\\TrustedPeople" in iss   # no elevation
    assert "Add-AppxPackage -Path '{app}\\echo-identity.msix' -ExternalLocation '{app}'" in iss
    assert "Check: IdentityPackagePresent" in iss
    assert "Remove-AppxPackage" in iss


def test_the_installer_checks_for_the_package_before_running_that_step():
    iss = (REPO / "setup.iss").read_text(encoding="utf-8")
    assert "function IdentityPackagePresent: Boolean;" in iss
    assert "FileExists(ExpandConstant('{app}\\echo-identity.msix'))" in iss


def test_the_installer_and_the_manifests_name_the_same_package():
    iss = (REPO / "setup.iss").read_text(encoding="utf-8")
    sxs = ET.parse(MSIX / "echo.exe.manifest").getroot().find(f"{SXS}msix")
    assert f"Get-AppxPackage {sxs.get('packageName')}" in iss


def test_the_build_files_do_not_end_up_with_mixed_line_endings():
    """setup.iss is CRLF and build.bat is LF in the repo. git may hand either over in the other
    style on Windows (core.autocrlf), but a half-converted file would show up as a huge diff."""
    raw = (REPO / "setup.iss").read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")          # all CRLF, never mixed
    raw = (REPO / "build.bat").read_bytes()
    assert raw.count(b"\r\n") in (0, raw.count(b"\n"))     # all LF, or all CRLF after a checkout


def test_the_private_key_and_the_package_never_land_in_git():
    ignore = (REPO / ".gitignore").read_text(encoding="utf-8")
    assert "dist/" in ignore
    stray = [p.name for p in REPO.rglob("*") if p.suffix in (".pfx", ".msix") and ".git" not in p.parts]
    assert stray == []


def test_the_logos_the_manifest_points_at_are_real_pngs():
    import struct
    for name, size in (("Square150x150Logo.png", 150), ("Square44x44Logo.png", 44), ("StoreLogo.png", 50)):
        raw = (MSIX / "Assets" / name).read_bytes()
        assert raw[:8] == b"\x89PNG\r\n\x1a\n"                 # a real png, not a renamed file
        width, height = struct.unpack(">II", raw[16:24])          # IHDR carries the size
        assert (width, height) == (size, size)
