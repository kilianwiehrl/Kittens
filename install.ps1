<#
.SYNOPSIS
  Installs or updates the Kittens extension in Blender and enables it.

.DESCRIPTION
  Builds the extension from the "kittens" folder and installs it into Blender's own user extensions repository
  ("user_default") – Blender itself knows where that folder is, so no path has to be given. Running it again
  updates the installed copy. Afterwards the add-on preference "Settings file" points to this repository's
  modeler.local.json (if it exists), so Kittens finds the local settings.

  Blender is taken from -Blender, else the environment variable KITTENS_BLENDER, else "blender" in
  modeler.local.json; such a path is used as given. With none of them the script looks for Blender 5.2 in the
  standard install folders (Program Files\Blender Foundation\Blender 5.2 and Steam's steamapps\common\Blender, in
  every library Steam uses), then at the program registered for .blend files, then at blender.exe on PATH. Only 5.2
  counts; of several installs it takes the newest and prints which one and where it found it.

.EXAMPLE
  .\install.ps1
.EXAMPLE
  .\install.ps1 -Blender "C:\path\to\blender.exe"
#>
param(
    [string]$Blender = "",
    [string]$Settings = ""
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$repo = "user_default"
$package = "bl_ext.$repo.kittens"

if (-not $Settings) { $Settings = Join-Path $root "modeler.local.json" }
. (Join-Path $root "find_blender.ps1")

$found = $null
try {
    $found = Resolve-KittensBlender -Blender $Blender -Environment $env:KITTENS_BLENDER -SettingsFile $Settings
}
catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
if (-not $found.Path) {
    Write-Host (Get-BlenderProblemMessage $found) -ForegroundColor Red
    exit 1
}
$Blender = $found.Path
if ($found.Explicit) {
    Write-Host "== Blender: $Blender (from $($found.Source))"
}
else {
    Write-Host "== Blender: $($found.Version) from $($found.Source): $Blender"
}

function Invoke-Blender {
    param([string[]]$Arguments, [string]$Step)
    # Blender also writes to stderr; Windows PowerShell must not treat that as a failure – the exit code decides.
    $ErrorActionPreference = "Continue"
    & $Blender @Arguments
    if ($LASTEXITCODE -ne 0) {
        Write-Error "Blender failed while ${Step} (exit code $LASTEXITCODE)."
        exit 1
    }
}

$build = Join-Path ([System.IO.Path]::GetTempPath()) ("kittens-build-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $build | Out-Null
try {
    Write-Host "== Building the extension"
    Invoke-Blender -Step "building" -Arguments @(
        "--factory-startup", "--command", "extension", "build",
        "--source-dir", (Join-Path $root "kittens"), "--output-dir", $build)
    $zip = Get-ChildItem $build -Filter "kittens-*.zip" | Select-Object -First 1
    if (-not $zip) { Write-Error "The build made no kittens-*.zip in $build."; exit 1 }

    Write-Host "== Installing $($zip.Name) into Blender's '$repo' repository"
    Invoke-Blender -Step "installing" -Arguments @(
        "--command", "extension", "install-file", "--repo", $repo, "--enable", $zip.FullName)
}
finally {
    Remove-Item -Recurse -Force $build -ErrorAction SilentlyContinue
}

Write-Host "== Checking the add-on and setting its settings file"
$settingsValue = ""
if (Test-Path $Settings) { $settingsValue = (Resolve-Path $Settings).Path }
$script = Join-Path ([System.IO.Path]::GetTempPath()) ("kittens-install-" + [guid]::NewGuid().ToString("N") + ".py")
@"
import sys
import addon_utils
import bpy

package = "$package"
settings_file = r"""$settingsValue"""
addon_utils.enable(package, default_set=True)
addon = bpy.context.preferences.addons.get(package)
if addon is None:
    print("Kittens is not enabled after installing.")
    sys.exit(1)
if settings_file:
    addon.preferences.settings_file = settings_file
bpy.ops.wm.save_userpref()
folder = bpy.utils.user_resource("EXTENSIONS", path="$repo")
print("Kittens installed in", folder, "and enabled; settings file:", settings_file or "(none)")
"@ | Set-Content -Path $script -Encoding UTF8
try {
    Invoke-Blender -Step "checking the add-on" -Arguments @(
        "--background", "--python-exit-code", "1", "--python", $script)
}
finally {
    Remove-Item -Force $script -ErrorAction SilentlyContinue
}
Write-Host "Done. Restart Blender if it is open."
