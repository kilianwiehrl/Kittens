# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-56: install.ps1 finds Blender 5.2 by itself.

The search lives in ``find_blender.ps1`` and takes the places to look at, the version reader and the registry value
reader as seams, so most tests need no Blender installation: they build a fake folder tree in the test's temp folder,
where every fake ``blender.exe`` has a ``.version`` file that the fake reader returns, and pass a fake ``.blend``
command line, fake registry values and a fake PATH. The last tests run ``install.ps1`` for real, into a throw-away
Blender user folder (``BLENDER_USER_RESOURCES``): once with this Blender's folder on ``PATH`` and no ``blender`` in
the settings file, so the search has to find it, and once with a settings path that does not exist, which must stop
before doing anything.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

FIND = helpers.REPO_ROOT / "find_blender.ps1"
INSTALL = helpers.REPO_ROOT / "install.ps1"

# Runs the real functions: every fake exe's "<path>.version" file holds what "blender --version" would print, and
# Registry (optional) replaces the registry lookup with the given "key|value name" -> text map.
HARNESS = r"""
param([string]$Find, [string]$Spec)
$ErrorActionPreference = "Stop"
. $Find
$data = Get-Content -LiteralPath $Spec -Raw -Encoding UTF8 | ConvertFrom-Json
if ($data.Registry) {
    $values = @{}
    foreach ($pair in $data.Registry.PSObject.Properties) { $values[$pair.Name] = [string]$pair.Value }
    function Get-RegistryText {
        param([string]$Key, [string]$Name = "")
        $id = if ($Name) { "$Key|$Name" } else { $Key }
        if ($values.ContainsKey($id)) { return [string]$values[$id] }
        return ""
    }
}
$places = @{
    InstallRoots = @($data.InstallRoots)
    SteamRoots = @($data.SteamRoots)
    BlendCommand = [string]$data.BlendCommand
    PathFolders = @($data.PathFolders)
}
$VersionOf = {
    param($Exe)
    $file = "$Exe.version"
    if (Test-Path -LiteralPath $file -PathType Leaf) { return (Get-Content -LiteralPath $file -Raw -Encoding UTF8) }
    return ""
}
$search = Find-Blender52 -Places $places -VersionOf $VersionOf
$resolved = $null
$errorText = ""
try {
    $resolved = Resolve-KittensBlender -Blender ([string]$data.Blender) -Environment ([string]$data.Environment) `
        -SettingsFile ([string]$data.SettingsFile) -Places $places -VersionOf $VersionOf
}
catch {
    $errorText = $_.Exception.Message
}
$command = [string](Get-BlendFileCommand)
$machine = Get-SearchPlaces
$out = [pscustomobject]@{
    Path = [string]$search.Path
    Version = [string]$search.Version
    Source = [string]$search.Source
    InstallRoots = [string[]]@($machine.InstallRoots)
    SteamRoots = [string[]]@($machine.SteamRoots)
    Rejected = [string[]]@($search.Rejected)
    ResolvedPath = ""
    ResolvedVersion = ""
    ResolvedSource = ""
    ResolvedExplicit = $false
    Problem = ""
    Missing = ""
    Message = ""
    Association = $command
    AssociationExe = [string](Get-CommandExecutable $command)
    Error = $errorText
}
if ($resolved) {
    $out.ResolvedPath = [string]$resolved.Path
    $out.ResolvedVersion = [string]$resolved.Version
    $out.ResolvedSource = [string]$resolved.Source
    $out.ResolvedExplicit = [bool]$resolved.Explicit
    $out.Problem = [string]$resolved.Problem
    $out.Missing = [string]$resolved.Missing
    $out.Message = [string](Get-BlenderProblemMessage $resolved)
}
$out | ConvertTo-Json -Depth 4
"""

USER_CHOICE = (r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.blend\UserChoice|ProgId")
COMMAND_KEY = r"HKCU:\Software\Classes\Blender.Test\shell\open\command"


def _powershell():
    for name in ("pwsh", "powershell"):
        found = shutil.which(name)
        if found:
            return found
    helpers.skip("PowerShell is not installed")


def _run_powershell(arguments, env=None, timeout=600):
    command = [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", *arguments]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=timeout)
    print(result.stdout[-3000:], result.stderr[-3000:])
    return result


def _folder(name):
    folder = helpers.temp_dir() / "find-blender" / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _exe(folder, version):
    """A fake blender.exe with what its --version answers in a sidecar file for the harness' fake reader."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / "blender.exe"
    exe.write_bytes(b"")
    (folder / "blender.exe.version").write_text(f"Blender {version}\n\tbuild date: 2026-01-01\n", encoding="utf-8")
    return exe


def _search(install_roots=(), steam_roots=(), blend_command="", path_folders=(), blender="", environment="",
            settings_file="", registry=None):
    spec = {
        "InstallRoots": [str(path) for path in install_roots],
        "SteamRoots": [str(path) for path in steam_roots],
        "BlendCommand": blend_command,
        "PathFolders": [str(path) for path in path_folders],
        "Blender": str(blender),
        "Environment": str(environment),
        "SettingsFile": str(settings_file) if settings_file else "",
    }
    if registry is not None:
        spec["Registry"] = registry
    folder = _folder("powershell")
    spec_file = folder / "places.json"
    spec_file.write_text(json.dumps(spec), encoding="utf-8")
    script = folder / "search.ps1"
    script.write_text(HARNESS, encoding="utf-8")
    result = _run_powershell([str(script), str(FIND), str(spec_file)])
    assert result.returncode == 0, f"the search failed ({result.returncode})"
    return json.loads(result.stdout)


def _list(value):
    if not value:
        return []
    return [value] if isinstance(value, str) else list(value)


def _rejected(result):
    return _list(result["Rejected"])


def test_finds_the_newest_52_in_the_standard_and_steam_folders():
    folder = _folder("folders")
    _exe(folder / "programs" / "Blender Foundation" / "Blender 5.2", "5.2.1")
    steam = _exe(folder / "steam" / "steamapps" / "common" / "Blender", "5.2.9")
    result = _search(install_roots=[folder / "programs"], steam_roots=[folder / "steam"])
    assert result["Path"].lower() == str(steam).lower(), result
    assert result["Version"] == "5.2.9", result
    assert result["Source"] == "the Steam folder", result


def test_finds_a_steam_library_on_another_drive():
    folder = _folder("steam-library")
    steam = folder / "steam"
    library = folder / "library"
    exe = _exe(library / "steamapps" / "common" / "Blender", "5.2.6")
    (steam / "steamapps").mkdir(parents=True, exist_ok=True)
    quoted = str(library).replace("\\", "\\\\")
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"' + quoted + '"\n\t}\n}\n', encoding="utf-8")
    result = _search(steam_roots=[steam])
    assert result["Path"].lower() == str(exe).lower(), result
    assert result["Source"] == "the Steam folder", result


def test_reads_the_blend_file_association():
    folder = _folder("association")
    exe = _exe(folder / "Blender 5.2", "5.2.4")
    for command in (f'"{exe}" "%1"', f'{exe} --some-argument "%1"'):
        result = _search(blend_command=command)
        assert result["Path"].lower() == str(exe).lower(), (command, result)
        assert result["Source"] == "the .blend file association", result


def test_reads_the_registry_association():
    folder = _folder("registry")
    exe = _exe(folder / "Blender 5.2", "5.2.4")
    command = f'"{exe}" "%1"'
    hkcu_blend = r"HKCU:\Software\Classes\.blend"
    hklm_blend = r"HKLM:\Software\Classes\.blend"
    hklm_command = r"HKLM:\Software\Classes\Blender.Test\shell\open\command"
    cases = {
        "user choice": {USER_CHOICE: "Blender.Test", COMMAND_KEY: command},
        "user ProgId": {hkcu_blend: "Blender.Test", COMMAND_KEY: command},
        "machine ProgId and command": {hklm_blend: "Blender.Test", hklm_command: command},
        "machine command only": {USER_CHOICE: "Blender.Test", hklm_command: command},
    }
    for case, registry in cases.items():
        result = _search(registry=registry)
        assert result["Association"] == command, (case, result)
        assert result["AssociationExe"].lower() == str(exe).lower(), (case, result)

    result = _search(registry={})
    assert result["Association"] == "" and result["AssociationExe"] == "", result


def test_the_windows_launcher_means_the_blender_next_to_it():
    folder = _folder("launcher")
    exe = _exe(folder / "Blender 5.2", "5.2.4")
    launcher = exe.parent / "blender-launcher.exe"
    launcher.write_bytes(b"")
    result = _search(blend_command=f'"{launcher}" "%1"')
    assert result["Path"].lower() == str(exe).lower(), result


def test_finds_blender_on_path_and_reports_other_versions():
    folder = _folder("path")
    _exe(folder / "old", "4.2.0")
    _exe(folder / "older", "5.1.9")
    result = _search(path_folders=[folder / "old", folder / "older"])
    assert result["Path"] == "" and result["Version"] == "" and result["Source"] == "", result
    assert len(_rejected(result)) == 2, result
    assert any("4.2.0" in entry for entry in _rejected(result)), result
    assert any("5.1.9" in entry for entry in _rejected(result)), result

    good = _exe(folder / "good", "5.2.0")
    result = _search(path_folders=[folder / "old", folder / "older", folder / "good"])
    assert result["Path"].lower() == str(good).lower(), result
    assert result["Version"] == "5.2.0" and result["Source"] == "PATH", result
    assert len(_rejected(result)) == 2, result


def test_accepts_only_52_and_reads_a_version_without_patch():
    folder = _folder("versions")
    _exe(folder / "five_zero", "5.0.1")
    _exe(folder / "six", "6.0.0")
    five_two = _exe(folder / "five_two", "5.2")
    result = _search(path_folders=[folder / "five_zero", folder / "six", folder / "five_two"])
    assert result["Path"].lower() == str(five_two).lower(), result
    assert result["Version"] == "5.2.0", result
    assert len(_rejected(result)) == 2, result


def test_nothing_found_says_how_to_give_the_path():
    folder = _folder("empty")
    (folder / "blender.exe").mkdir()  # a folder named like the exe is not a Blender
    result = _search(path_folders=[folder])
    assert result["Path"] == "" and _rejected(result) == [], result
    message = result["Message"]
    assert "Blender 5.2 not found" in message, message
    for way in ("-Blender", "KITTENS_BLENDER", "modeler.local.json"):
        assert way in message, message


def test_message_names_the_versions_that_were_not_used():
    folder = _folder("message")
    _exe(folder / "Blender 4.2", "4.2.0")
    result = _search(path_folders=[folder / "Blender 4.2"])
    assert result["Path"] == "", result
    assert "Found but not used" in result["Message"], result["Message"]
    assert "Blender 4.2.0" in result["Message"], result["Message"]


def test_an_explicit_path_wins_and_the_search_is_skipped():
    folder = _folder("explicit")
    given = _exe(folder / "given", "5.2.1")
    newer = _exe(folder / "newer", "5.2.9")
    settings = folder / "modeler.local.json"
    settings.write_text(json.dumps({"blender": str(newer)}), encoding="utf-8")

    result = _search(path_folders=[folder / "newer"], blender=given, environment=newer, settings_file=settings)
    assert result["ResolvedPath"].lower() == str(given).lower(), result
    assert result["ResolvedSource"] == "-Blender" and result["ResolvedExplicit"] is True, result
    assert result["ResolvedVersion"] == "", result

    result = _search(path_folders=[folder / "newer"], environment=given, settings_file=settings)
    assert result["ResolvedPath"].lower() == str(given).lower(), result
    assert result["ResolvedSource"] == "KITTENS_BLENDER", result

    result = _search(path_folders=[folder / "newer"], settings_file=settings)
    assert result["ResolvedPath"].lower() == str(newer).lower(), result
    assert result["ResolvedSource"] == "modeler.local.json", result

    result = _search(path_folders=[folder / "newer"])
    assert result["ResolvedPath"].lower() == str(newer).lower(), result
    assert result["ResolvedSource"] == "PATH" and result["ResolvedExplicit"] is False, result
    assert result["ResolvedVersion"] == "5.2.9", result


def test_a_named_path_that_does_not_exist_is_reported():
    folder = _folder("missing")
    missing = folder / "moved" / "blender.exe"
    result = _search(blender=missing, path_folders=[folder])
    assert result["ResolvedPath"] == "" and result["ResolvedExplicit"] is True, result
    assert result["Missing"].lower() == str(missing).lower(), result
    assert "does not exist" in result["Message"], result["Message"]
    assert str(missing) in result["Message"] and "-Blender" in result["Message"], result["Message"]


def test_a_folder_is_not_a_blender():
    folder = _folder("folder")
    result = _search(blender=folder)
    assert result["ResolvedPath"] == "" and result["ResolvedExplicit"] is True, result
    assert "is a folder, not blender.exe" in result["Message"], result["Message"]


def test_a_blank_path_is_not_given():
    folder = _folder("blank")
    good = _exe(folder / "good", "5.2.3")
    result = _search(blender="   ", path_folders=[folder / "good"])
    assert result["ResolvedPath"].lower() == str(good).lower(), result
    assert result["ResolvedExplicit"] is False and result["ResolvedSource"] == "PATH", result


def test_a_missing_settings_path_points_at_the_search():
    """KIT-60: the message names the settings file Blender was looked up in, whatever it is called."""
    folder = _folder("settings-missing")
    for name in ("modeler.local.json", "other.json"):
        settings = folder / name
        settings.write_text(json.dumps({"blender": str(folder / "moved" / "blender.exe")}), encoding="utf-8")
        result = _search(settings_file=settings)
        assert result["ResolvedPath"] == "", result
        assert result["ResolvedSource"] == name, result
        assert f'empty "blender" in {name}' in result["Message"], result["Message"]
        # The last hint must name the same file, not always modeler.local.json.
        assert f'"blender": "C:/path/to/blender.exe" in {name}' in result["Message"], result["Message"]


def test_a_broken_settings_file_is_a_clear_error():
    folder = _folder("broken")
    settings = folder / "modeler.local.json"
    settings.write_text("{ not json", encoding="utf-8")
    result = _search(settings_file=settings)
    assert result["ResolvedPath"] == "", result
    assert "Cannot read settings file" in result["Error"], result
    assert settings.name in result["Error"], result


def test_an_explicit_path_ignores_a_broken_settings_file():
    folder = _folder("explicit-broken-settings")
    given = _exe(folder / "given", "5.2.2")
    settings = folder / "modeler.local.json"
    settings.write_text("{ not json", encoding="utf-8")
    result = _search(blender=given, settings_file=settings)
    assert result["Error"] == "", result
    assert result["ResolvedPath"].lower() == str(given).lower(), result


def test_a_settings_file_that_is_not_an_object_is_rejected():
    folder = _folder("settings-list")
    settings = folder / "modeler.local.json"
    settings.write_text(json.dumps([{"blender": str(folder / "blender.exe")}]), encoding="utf-8")
    result = _search(settings_file=settings)
    assert result["ResolvedPath"] == "", result
    assert "must hold a JSON object" in result["Error"], result


def _windows_only(what):
    """Skip on other systems: the Blender search looks only where Windows installs Blender."""
    if os.name != "nt":
        helpers.skip(f"Windows only: {what}")


def test_reads_program_files_and_steam_from_this_machine():
    _windows_only("needs the Program Files folder")
    folder = _folder("machine")
    steam = folder / "Steam"
    result = _search(registry={r"HKCU:\Software\Valve\Steam|SteamPath": str(steam)})
    assert str(steam).lower() in [str(path).lower() for path in _list(result["SteamRoots"])], result
    program_files = os.environ.get("ProgramFiles", "").lower()
    assert program_files, "this test needs a Windows Program Files folder"
    assert program_files in [str(path).lower() for path in _list(result["InstallRoots"])], result


def _install_environment():
    env = dict(os.environ)
    env["BLENDER_USER_RESOURCES"] = str(helpers.temp_dir() / "blender-user")
    for name in ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_EXTENSIONS", "BLENDER_USER_DATAFILES",
                 "KITTENS_BLENDER"):
        env.pop(name, None)
    return env


def test_install_finds_blender_without_any_path_given():
    _windows_only("the search looks for blender.exe")
    env = _install_environment()
    blender_folder = str(Path(bpy.app.binary_path).parent)
    path_key = next((key for key in env if key.upper() == "PATH"), "Path")
    env[path_key] = blender_folder + os.pathsep + env.get(path_key, "")

    settings = helpers.temp_dir() / "no-blender.json"
    settings.write_text('{"profile": "st_operators"}', encoding="utf-8")
    result = _run_powershell([str(INSTALL), "-Settings", str(settings)], env=env)
    assert result.returncode == 0, f"install.ps1 exit code {result.returncode}"
    assert re.search(r"== Blender: 5\.2\.\d+ from (PATH|the \.blend file association|the standard Blender folder|"
                     r"the Steam folder):", result.stdout), result.stdout[-2000:]
    installed = helpers.temp_dir() / "blender-user" / "extensions" / "user_default" / "kittens"
    assert (installed / "blender_manifest.toml").is_file(), f"not installed into {installed}"
    assert str(settings) in result.stdout, "the settings file preference was not set"


def test_install_stops_when_the_named_path_does_not_exist():
    settings = helpers.temp_dir() / "broken.json"
    missing = helpers.temp_dir() / "moved" / "blender.exe"
    settings.write_text(json.dumps({"blender": str(missing)}), encoding="utf-8")
    result = _run_powershell([str(INSTALL), "-Settings", str(settings)], env=_install_environment())
    assert result.returncode == 1, f"install.ps1 exit code {result.returncode}"
    assert "does not exist" in result.stdout, result.stdout[-2000:]
    assert str(missing) in result.stdout, result.stdout[-2000:]


def test_install_names_the_settings_file_it_took_blender_from():
    """KIT-60: -Settings other.json prints "(from other.json)", not always modeler.local.json."""
    settings = helpers.temp_dir() / "other.json"
    settings.write_text(json.dumps({"blender": bpy.app.binary_path, "profile": ""}), encoding="utf-8")
    result = _run_powershell([str(INSTALL), "-Settings", str(settings)], env=_install_environment())
    assert result.returncode == 0, f"install.ps1 exit code {result.returncode}"
    assert re.search(r"== Blender: .* \(from other\.json\)", result.stdout), result.stdout[-2000:]
    assert "modeler.local.json" not in result.stdout, result.stdout[-2000:]


def test_install_takes_the_example_settings_as_they_are():
    """KIT-60: the example ships an empty "blender", so copying it and running install.ps1 finds Blender itself."""
    _windows_only("the search looks for blender.exe")
    example = helpers.REPO_ROOT / "modeler.local.example.json"
    values = json.loads(example.read_text(encoding="utf-8"))
    assert values.get("blender") == "", values

    env = _install_environment()
    blender_folder = str(Path(bpy.app.binary_path).parent)
    path_key = next((key for key in env if key.upper() == "PATH"), "Path")
    env[path_key] = blender_folder + os.pathsep + env.get(path_key, "")

    settings = helpers.temp_dir() / "modeler.local.example.json"
    shutil.copyfile(example, settings)
    result = _run_powershell([str(INSTALL), "-Settings", str(settings)], env=env)
    assert result.returncode == 0, f"install.ps1 exit code {result.returncode}"
    assert "does not exist" not in result.stdout, result.stdout[-2000:]
    assert re.search(r"== Blender: 5\.2\.\d+ from ", result.stdout), result.stdout[-2000:]


def test_install_reports_a_broken_settings_file_cleanly():
    settings = helpers.temp_dir() / "broken-wiring.json"
    settings.write_text("{ not json", encoding="utf-8")
    result = _run_powershell([str(INSTALL), "-Settings", str(settings)], env=_install_environment())
    assert result.returncode == 1, f"install.ps1 exit code {result.returncode}"
    assert "Cannot read settings file" in result.stdout, result.stdout[-2000:]
    assert "At line:" not in result.stdout, result.stdout[-2000:]


if __name__ == "__main__":
    helpers.run(globals())
