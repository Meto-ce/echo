"""The build and the installer are text, so their promises can be checked without Windows.

None of this runs build.bat or setup.iss (no Windows here). It checks the things that
used to break: a per-user install with no UAC, no permission fix-ups, the identity
blocks kept whole, and a build that says why it stopped instead of closing the window.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build() -> str:
    return (ROOT / "build.bat").read_text(encoding="utf-8")


def setup() -> str:
    return (ROOT / "setup.iss").read_text(encoding="utf-8")


# -- setup.iss ----------------------------------------------------------------
def test_the_installer_is_per_user_and_never_elevates():
    text = setup()
    assert "PrivilegesRequired=lowest" in text
    assert "PrivilegesRequired=admin" not in text
    assert "DefaultDirName={localappdata}\\Programs\\echo" in text
    assert "ArchitecturesInstallIn64BitMode" not in text          # that one needs elevation


def test_the_installer_does_not_hand_out_folder_permissions_any_more():
    text = setup()
    assert "users-modify" not in text
    assert "Permissions:" not in text


def test_the_installer_shortcuts_and_startup_are_for_this_user():
    text = setup()
    assert "{userprograms}\\echo" in text and "{userdesktop}\\echo" in text
    assert "{autoprograms}" not in text and "{autodesktop}" not in text
    assert 'Root: HKCU; Subkey: "Software\\Microsoft\\Windows\\CurrentVersion\\Run"' in text


def test_the_identity_package_is_trusted_for_this_user_only():
    text = setup()
    assert "Cert:\\CurrentUser\\TrustedPeople" in text
    assert "Cert:\\LocalMachine" not in text
    assert "Add-AppxPackage" in text and "-ExternalLocation" in text
    assert "IdentityPackagePresent" in text and "skipifsourcedoesntexist" in text


def test_the_installer_refuses_to_make_a_second_copy_beside_an_all_users_one():
    text = setup()
    assert "function InitializeSetup" in text
    assert "HKLM" in text and "{commonpf}\\echo" in text
    assert "uninstall the old copy" in text


def test_the_installer_skips_the_model_downloader_when_the_build_has_none():
    text = setup()
    assert 'Source: "dist\\model_downloader.exe"' in text and "skipifsourcedoesntexist" in text
    assert "ModelDownloaderPresent" in text


def test_the_version_still_comes_from_one_file():
    assert 'FileRead(VerFile)' in setup()
    assert (ROOT / "VERSION").is_file()


# -- build.bat ----------------------------------------------------------------
def test_every_step_of_the_build_says_what_failed_and_stops():
    text = build()
    assert "Build FAILED at the '%STEP%' step." in text
    assert "build.log" in text
    assert "exit /b 1" in text
    assert text.count("set \"STEP=") >= 8


def test_the_build_finds_a_modern_python_and_reports_the_version():
    text = build()
    for version in ("3.12", "3.11", "3.13", "3.10", "3.14"):
        assert version in text
    assert "sys.version_info[0]" in text             # the probe asks for the number itself


def test_a_missing_optional_package_does_not_stop_the_build():
    text = build()
    assert ":optional" in text
    assert 'echo [echo] optional package skipped: %~1' in text
    assert "MISSING" in text


def test_the_identity_step_is_still_whole_and_only_warns():
    text = build()
    assert text.count("===== echo identity package (sparse MSIX) - start =====") == 1
    assert text.count("===== echo identity package (sparse MSIX) - end =====") == 1
    assert "pack-msix.ps1" in text
    block = text.split("===== echo identity package (sparse MSIX) - start =====")[1].split("===== echo identity package")[0]
    # a missing SDK never stops the build: it is remembered and the installer is built without it.
    # The one stop allowed in this block is the guard for a missing app (see the test below).
    assert 'set "MISSING=%MISSING% identity-package"' in block
    assert sum(1 for line in block.splitlines() if "goto :failed" in line) == 1


def test_the_self_check_reads_the_real_exit_code_of_a_windowed_exe():
    text = build()
    assert "Start-Process" in text and "-PassThru" in text and "$p.ExitCode" in text
    assert "selfcheck.txt" in text


def test_the_installer_step_hands_back_a_usable_app_when_inno_is_missing():
    text = build()
    assert "exit /b 2" in text
    assert "echo itself is ready: dist\\echo\\echo.exe" in text


def test_the_packaging_script_can_fetch_the_tools_without_the_sdk():
    text = (ROOT / "packaging" / "msix" / "pack-msix.ps1").read_text(encoding="utf-8")
    assert "Microsoft.Windows.SDK.BuildTools" in text
    assert "nuget.org" in text
    assert "build\\sdk-tools" in text
    assert "function Get-NuGetTool" in text


# -- the Python probe: a version number, not an exit code ---------------------
def test_the_python_probe_reads_the_version_the_interpreter_prints():
    text = build()
    assert "sys.version_info[0]" in text           # it asks for a number
    assert "PROBE_VER" in text and "PROBE_OK" in text
    assert "if %%A GTR 3" in text and "if %%A EQU 3 if %%B GEQ 10" in text   # 3.10 or newer
    assert "if not defined PROBE_VER exit /b 0" in text     # no output means no Python
    assert "findstr /r /c:" in text                # and the answer has to look like a version


def test_the_probe_never_decides_from_an_exit_code():
    text = build()
    assert "py -%~1 -c" not in text                # the old exit-code probe is gone
    assert "if not errorlevel 1 set \"PYTHON=py" not in text
    assert ":try_python" not in text


def test_the_candidates_are_tried_in_order_and_none_of_them_stops_the_search():
    text = build()
    order = 'for %%V in (3.12 3.11 3.13 3.10 3.14) do ('
    assert order in text
    assert 'if not defined PYTHON call :probe "py -%%V"' in text
    assert 'if not defined PYTHON call :probe "py -3" "py -3"' in text
    assert 'if not defined PYTHON call :probe "python" "python"' in text


def test_the_log_says_the_real_version_and_a_one_line_program_proves_it_runs():
    text = build()
    assert 'call :say "Using Python %PYTHON_VERSION% (%PYTHON_LABEL%)"' in text
    assert """%PYTHON% -c "print(1)" """ in text
    assert 'if not "%SANITY%"=="1"' in text


def test_the_build_makes_no_virtual_environment_and_uses_none():
    text = build()
    assert " -m venv" not in text
    assert "VPY" not in text
    assert "Scripts\\python.exe" not in text
    assert "activate.bat" not in text
    assert "rmdir /s /q \".venv-build\"" not in text     # his folder is never deleted


def test_an_old_venv_folder_is_mentioned_once_and_left_alone():
    text = build()
    mentions = [l for l in text.splitlines() if ".venv-build" in l]
    assert len(mentions) <= 3, mentions                      # a heading, a test, one sentence
    notice = [l for l in mentions if "no longer uses it" in l]
    assert len(notice) == 1, mentions
    assert "you can delete it" in notice[0]
    assert not any("rmdir" in l for l in mentions)


def test_every_step_uses_the_python_the_probe_chose():
    text = build()
    assert "%PYTHON% -m pip install" in text
    assert "%PYTHON% -m pytest -q" in text
    assert "%PYTHON% -m PyInstaller --noconfirm --clean echo.spec" in text
    assert "call :probe" in text                       # the probe still chooses it


def test_no_other_probe_trusts_an_exit_code_for_a_program_being_there():
    text = build()
    assert "where winget >nul 2>&1" not in text
    assert 'for /f "delims=" %%W in (' in text      # winget is found by its path output


def test_the_requirements_ask_for_qt_without_the_parts_echo_never_loads():
    req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    lines = [l.split("#")[0].strip() for l in req.splitlines()]
    names = [l for l in lines if l]
    assert any(n.lower().startswith("pyside6-essentials") for n in names), names
    assert not any(n.lower().startswith("pyside6>") or n.lower() == "pyside6" for n in names), names


def test_the_build_installs_the_essentials_wheel_and_never_the_full_bundle():
    text = build()
    assert 'call :need_package "PySide6-Essentials" "PySide6"' in text
    assert "pip install PySide6" not in text
    assert "pip install PySide6-" not in text


def test_every_pip_call_survives_a_connection_that_drops():
    text = build()
    for flag in ("--prefer-binary", "--only-binary :all:", "--timeout 60",
                 "--retries 10", "--resume-retries 20"):
        assert flag in text, flag
    assert "--no-cache-dir" not in text      # the cache is what makes a retry cheap


def test_a_package_that_already_imports_is_not_installed():
    text = build()
    assert ":need_package" in text
    assert '%PYTHON% -c "import %~2" >nul 2>&1' in text
    assert "is already installed" in text
    # an installed but too-old Qt is updated instead of trusted
    assert 'call :need_package "PySide6-Essentials" "PySide6" "6.6"' in text
    assert "is here but older than %~3" in text
    # the import is tried before anything is downloaded, and again after
    head = text.split("\n:need_package", 1)[1].split("\n:find_iscc", 1)[0]
    assert head.index("import %~2") < head.index("call :pip")


def test_packages_go_to_the_user_folder_and_a_refusal_is_named():
    text = build()
    assert "site.ENABLE_USER_SITE" in text
    assert 'set "PIPUSER=--user"' in text
    assert "%PYTHON% -m pip install %PIPUSER% --prefer-binary" in text
    assert "refused --user" in text                      # the plain fallback is logged
    assert "%PYTHON% -m pip install --prefer-binary --only-binary :all:" in text
    assert "went into its own site-packages instead" in text


def test_a_core_package_that_will_not_install_names_itself_and_one_command():
    text = build()
    assert 'set "CORE_FAILED=PySide6-Essentials"' in text
    assert 'set "CORE_FAILED=numpy"' in text
    assert "%CORE_FAILED% would not install" in text
    assert "--resume-retries 20 %CORE_FAILED%" in text      # the one command he can paste
    assert "Nothing else was touched" in text


def test_the_build_says_whether_the_built_app_will_have_media():
    text = build()
    assert 'import winrt.windows.media.control' in text
    assert 'import winrt.windows.storage.streams' in text
    assert "The media section will be OFF in this build" in text
    assert "Media ready: winrt media control and the pycaw peak meter" in text
    assert "bars will come from the clock animation" in text
    assert "winrt-Windows.Media.Control winrt-Windows.Storage.Streams" in text   # the one command


def test_the_steps_run_in_the_order_a_build_needs():
    """Tests gate the build, PyInstaller makes the exe, and only then is anything packaged.

    This is the regression that shipped an installer with no app inside it and ran the tests
    last: the order of the steps in this file is the whole safety property.
    """
    text = build()
    order = ['set "STEP=python"', 'set "STEP=core requirements"', 'set "STEP=tests"',
             'set "STEP=PyInstaller"', 'set "STEP=identity package"', 'set "STEP=self-check"',
             'set "STEP=Inno Setup"']
    positions = [text.index(marker) for marker in order]
    assert positions == sorted(positions), "the build steps are out of order: %s" % (positions,)


def test_a_failed_test_run_stops_the_build_before_anything_is_packaged():
    text = build()
    tests_at = text.index('set "STEP=tests"')
    block = text[tests_at:text.index('set "STEP=PyInstaller"')]
    assert "goto :failed" in block                 # a red suite ends the build right here
    assert "pack-msix" not in block and "ISCC" not in block


def test_nothing_is_packaged_when_there_is_no_exe_to_package():
    text = build()
    for step, next_step in (('set "STEP=identity package"', 'set "STEP=self-check"'),
                            ('set "STEP=Inno Setup"', "\n:failed\n")):
        block = text[text.index(step):text.index(next_step, text.index(step))]
        assert 'if not exist "dist\\echo\\echo.exe"' in block, step
        assert "goto :failed" in block, step
