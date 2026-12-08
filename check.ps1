# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Opens, saves and compares every model of the active profile (KIT-19).

.DESCRIPTION
  Starts headless Blender with check\run_check.py. The Python side opens every .glb under the active profile's
  model folders (through its .blend source when the profile names one), saves a copy into the system temp folder
  and compares the saved .blend and .glb with the original: size, vertex count (exact in the .blend, welded
  surface vertices in the .glb), triangles, materials, markers, bones and animations. When a source was opened,
  the game's own .glb is compared with it for bounds, markers and bones; the game build may bake the source's
  mesh, so its vertices and materials can differ on purpose. A model with no source of its own (an animation
  clip) is compared with its base model's source instead; one with neither a source nor a base is a
  base.source difference, so it cannot pass by being compared with itself.

  The full result list is written to reports\check-results.json and a readable report to
  reports\check-<date>.md (both git-ignored): totals, then one line per failure. Known exceptions in
  check\exceptions.txt (model | check | reason) are still listed but do not fail the run; an entry without a
  reason stops the check. Every difference is printed.

  The exit code is 0 when every model matches or only known exceptions remain; 1 when a model differs, or
  Blender/settings cannot be used; 2 when the check cannot start (no profile, game project, matching model or a
  broken exceptions list). The game project is never written to - only the temp folder gets copies, and it is
  deleted afterwards.

  Blender comes from -Blender, else KITTENS_BLENDER, else "blender" in the settings file, else the same search as
  install.ps1 (Blender 5.2). The settings file is this folder's modeler.local.json unless -Settings names another.

.EXAMPLE
  .\check.ps1

.EXAMPLE
  .\check.ps1 -Filter pistol_45

.EXAMPLE
  .\check.ps1 -Godot
#>
param(
    [string]$Blender = "",
    [string]$Settings = "",
    [string]$Filter = "",
    [switch]$Godot
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$reports = Join-Path $root "reports"
New-Item -ItemType Directory -Path $reports -Force | Out-Null
$results = Join-Path $reports "check-results.json"
# A failed run must not leave an older same-day report that looks like this run's result. The Python side uses
# the UTC day for the report name, so remove that file here before any setup check can exit.
$report = Join-Path $reports ("check-" + [DateTime]::UtcNow.ToString("yyyy-MM-dd") + ".md")
foreach ($stale in @($results, $report)) {
    if (Test-Path -LiteralPath $stale) {
        Remove-Item -LiteralPath $stale -Force -ErrorAction Stop
    }
}
# An explicitly named settings file must exist: falling back to another file could check the wrong game.
$settingsGiven = $PSBoundParameters.ContainsKey("Settings") -and ($Settings.Trim() -ne "")
if (-not $Settings) { $Settings = Join-Path $root "modeler.local.json" }
if ($settingsGiven -and -not (Test-Path -LiteralPath $Settings -PathType Leaf)) {
    Write-Host "The settings file does not exist: $Settings" -ForegroundColor Red
    exit 1
}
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

$temp = Join-Path ([System.IO.Path]::GetTempPath()) ("kittens-check-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $temp | Out-Null

$arguments = @(
    "--background", "--factory-startup", "--python-exit-code", "1",
    "--python", (Join-Path $root "check\run_check.py"),
    "--", "--temp", $temp, "--results", $results
)
if ($settingsGiven -or (Test-Path -LiteralPath $Settings -PathType Leaf)) {
    $arguments += @("--settings", (Resolve-Path -LiteralPath $Settings).Path)
}
if ($Filter) {
    $arguments += @("--filter", $Filter)
}
if ($Godot) {
    $arguments += "--godot"
}

$code = 1
try {
    # Blender also writes to stderr; Windows PowerShell must not treat that as a failure - the exit code decides.
    $ErrorActionPreference = "Continue"
    & $Blender @arguments
    $code = $LASTEXITCODE
}
finally {
    $ErrorActionPreference = "Stop"
    Remove-Item -Recurse -Force $temp -ErrorAction SilentlyContinue
}

exit $code
