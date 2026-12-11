# SPDX-License-Identifier: GPL-2.0-or-later
"""KIT-11: install.ps1 installs, updates and enables Kittens – in a throw-away Blender user folder.

The test points BLENDER_USER_RESOURCES at its temp folder, so the real Blender settings of this machine are never
touched. Then it runs install.ps1 twice (install, then update) and starts a fresh headless Blender that must have
Kittens enabled and registered. KIT-60: the extension carries the GPL-2.0 text as its own ``LICENSE``, a copy of
the repository's root file.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import helpers  # noqa: E402

PACKAGE = "bl_ext.user_default.kittens"

CHECK = f"""
import sys, bpy
addon = bpy.context.preferences.addons.get("{PACKAGE}")
if addon is None:
    print("Kittens is not enabled"); sys.exit(1)
module = sys.modules.get("{PACKAGE}")
if module is None or addon.preferences is None:
    print("Kittens is not registered"); sys.exit(1)
print("KITTENS_OK", addon.preferences.settings_file)
"""


def _powershell():
    for name in ("pwsh", "powershell"):
        found = shutil.which(name)
        if found:
            return found
    helpers.skip("PowerShell is not installed")


def _environment():
    env = dict(os.environ)
    env["BLENDER_USER_RESOURCES"] = str(helpers.temp_dir() / "blender-user")
    for name in ("BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS", "BLENDER_USER_EXTENSIONS", "BLENDER_USER_DATAFILES"):
        env.pop(name, None)
    return env


def _install(settings_file):
    command = [
        _powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(helpers.REPO_ROOT / "install.ps1"),
        "-Blender", bpy.app.binary_path, "-Settings", str(settings_file),
    ]
    result = subprocess.run(command, env=_environment(), capture_output=True, text=True, timeout=600)
    print(result.stdout[-3000:], result.stderr[-3000:])
    assert result.returncode == 0, f"install.ps1 exit code {result.returncode}"


def test_the_extension_has_the_root_license_text():
    """KIT-60: kittens/LICENSE is the repository's licence text, so every built extension ships it."""
    root = helpers.REPO_ROOT / "LICENSE"
    copy = helpers.REPO_ROOT / "kittens" / "LICENSE"
    assert copy.is_file(), f"{copy} is missing"
    assert copy.read_bytes() == root.read_bytes(), "kittens/LICENSE must be a copy of the root LICENSE"


def test_install_update_and_enable():
    settings_file = helpers.temp_dir() / "modeler.local.json"
    settings_file.write_text('{"profile": "st_operators"}', encoding="utf-8")

    _install(settings_file)
    installed = helpers.temp_dir() / "blender-user" / "extensions" / "user_default" / "kittens"
    assert (installed / "blender_manifest.toml").is_file(), f"not installed into {installed}"
    licence = installed / "LICENSE"
    assert licence.is_file(), "the installed extension must carry the GPL text"
    assert licence.read_bytes() == (helpers.REPO_ROOT / "LICENSE").read_bytes(), "installed LICENSE differs"
    marker = installed / "left_over_from_old_version.txt"
    marker.write_text("old", encoding="utf-8")

    _install(settings_file)  # update over the existing install
    assert not marker.exists(), "updating must replace the old installed copy"

    check = helpers.temp_dir() / "check_enabled.py"
    check.write_text(CHECK, encoding="utf-8")
    result = subprocess.run(
        [bpy.app.binary_path, "--background", "--python-exit-code", "1", "--python", str(check)],
        env=_environment(), capture_output=True, text=True, timeout=300,
    )
    print(result.stdout[-2000:], result.stderr[-2000:])
    assert result.returncode == 0 and "KITTENS_OK" in result.stdout, "Kittens not enabled in a fresh Blender"
    assert str(settings_file) in result.stdout, "the settings file preference was not set"


if __name__ == "__main__":
    helpers.run(globals())
