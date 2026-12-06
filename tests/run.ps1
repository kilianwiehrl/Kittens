<#
.SYNOPSIS
  Runs every tests/test_*.py in its own headless Blender; exits non-zero if any test fails.

.DESCRIPTION
  Each test file gets its own temp folder (environment variable KITTENS_TEST_TMP), which is deleted afterwards.
  Blender is taken from -Blender, else the environment variable KITTENS_BLENDER, else "blender" in
  modeler.local.json.

.EXAMPLE
  .\tests\run.ps1
.EXAMPLE
  .\tests\run.ps1 -Filter skeleton
#>
param(
    [string]$Blender = "",
    [string]$Filter = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$settings = Join-Path $root "modeler.local.json"

if (-not $Blender) { $Blender = $env:KITTENS_BLENDER }
if (-not $Blender -and (Test-Path $settings)) {
    $Blender = (Get-Content $settings -Raw -Encoding UTF8 | ConvertFrom-Json).blender
}
if (-not $Blender -or -not (Test-Path $Blender)) {
    Write-Error "Blender not found. Pass -Blender, set KITTENS_BLENDER, or put `"blender`" into modeler.local.json."
    exit 1
}

$tests = Get-ChildItem (Join-Path $PSScriptRoot "test_*.py") | Sort-Object Name
if ($Filter) { $tests = $tests | Where-Object { $_.Name -like "*$Filter*" } }
if (-not $tests) { Write-Error "No tests found."; exit 1 }

$failed = @()
foreach ($test in $tests) {
    Write-Host "== $($test.Name)"
    $temp = Join-Path ([System.IO.Path]::GetTempPath()) ("kittens-test-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $temp | Out-Null
    $env:KITTENS_TEST_TMP = $temp
    try {
        # Blender writes tracebacks to stderr; that must not stop the run (Windows PowerShell treats it as an error).
        $ErrorActionPreference = "Continue"
        & $Blender --background --factory-startup --python-exit-code 1 --python $test.FullName
        if ($LASTEXITCODE -ne 0) { $failed += $test.Name }
    }
    finally {
        $ErrorActionPreference = "Stop"
        Remove-Item Env:KITTENS_TEST_TMP -ErrorAction SilentlyContinue
        Remove-Item -Recurse -Force $temp -ErrorAction SilentlyContinue
    }
}

Write-Host ""
if ($failed.Count -gt 0) {
    Write-Host "FAILED: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "All $(@($tests).Count) test files passed." -ForegroundColor Green
exit 0
