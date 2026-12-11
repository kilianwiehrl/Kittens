# SPDX-License-Identifier: GPL-2.0-or-later
<#
.SYNOPSIS
  Where install.ps1 gets Blender from: an explicit path, else Blender 5.2 found on this machine.

.DESCRIPTION
  Dot-source this file; it only defines functions and runs nothing.

  Resolve-KittensBlender is what install.ps1 calls. It takes Blender from -Blender, else the environment variable
  KITTENS_BLENDER, else "blender" in the settings file (modeler.local.json unless -Settings names another) - an
  explicit path is used as given, and a path from the settings file is reported with that file's name. The search is
  skipped (a broken settings file is only read when it is the only source left). Only when none of those names a
  file does it search, in this order:

    1. the standard install folders: the "Blender Foundation\Blender 5.2" folder in Program Files;
    2. Steam: steamapps\common\Blender in the usual Steam folder, in the folder Steam's registry entry names, and in
       every library libraryfolders.vdf lists;
    3. the program registered for .blend files (the file association's open command);
    4. blender.exe on PATH.

  Only Blender 5.2.x is accepted: every candidate is asked "blender --version" (10 seconds at most), and of several
  5.2 installs the newest wins. A candidate that answers with another version, or with nothing, is reported back
  unselected.

  Find-Blender52 takes the places to look at and the version reader as parameters, so the tests run the search
  against a fake folder tree, a fake .blend command and a fake PATH, without Blender being installed.
#>

function New-BlenderResult {
    <# One result shape for Find-Blender52 and Resolve-KittensBlender. #>
    param(
        [string]$Path = "",
        [string]$Version = "",
        [string]$Source = "",
        [bool]$Explicit = $false,
        [string]$Problem = "",
        [string]$Missing = "",
        [string]$SettingsFile = "",
        [string[]]$Rejected = @()
    )
    return [pscustomobject]@{
        Path = $Path
        Version = $Version
        Source = $Source
        Explicit = $Explicit
        Problem = $Problem
        Missing = $Missing
        SettingsFile = $SettingsFile
        Rejected = $Rejected
    }
}

function Get-RegistryText {
    <# A registry value as text; "" when the key or the value is not there. #>
    param(
        [string]$Key,
        [string]$Name = ""
    )
    try {
        $item = Get-Item -LiteralPath $Key -ErrorAction Stop
        return [string]$item.GetValue($Name)
    }
    catch {
        return ""
    }
}

function Get-BlendFileCommand {
    <# The command Windows runs for a .blend file, or "". #>
    $userChoice = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.blend\UserChoice"
    $progId = Get-RegistryText $userChoice "ProgId"
    if (-not $progId) { $progId = Get-RegistryText "HKCU:\Software\Classes\.blend" }
    if (-not $progId) { $progId = Get-RegistryText "HKLM:\Software\Classes\.blend" }
    if (-not $progId) { return "" }
    foreach ($classes in @("HKCU:\Software\Classes", "HKLM:\Software\Classes")) {
        $command = Get-RegistryText "$classes\$progId\shell\open\command"
        if ($command) { return $command }
    }
    return ""
}

function Get-CommandExecutable {
    <# The exe in a shell command such as '"C:\path\to\blender.exe" "%1"'. #>
    param([string]$Command)
    $text = ([string]$Command).Trim()
    if (-not $text) { return "" }
    if ($text.StartsWith('"')) {
        $end = $text.IndexOf('"', 1)
        if ($end -gt 1) { return $text.Substring(1, $end - 1) }
        return ""
    }
    $match = [regex]::Match($text, '^(.*?\.exe)(?=\s|$)', "IgnoreCase")
    if ($match.Success) { return $match.Groups[1].Value }
    return ($text -split "\s+")[0]
}

function Resolve-BlenderLauncher {
    <# blender-launcher.exe (the Windows launcher) means blender.exe next to it, when there is one. #>
    param([string]$Exe)
    if (-not $Exe) { return "" }
    if ([System.IO.Path]::GetFileName($Exe) -ne "blender-launcher.exe") { return $Exe }
    $blender = Join-Path ([System.IO.Path]::GetDirectoryName($Exe)) "blender.exe"
    if (Test-Path -LiteralPath $blender -PathType Leaf) { return $blender }
    return $Exe
}

function Get-BlenderVersionOutput {
    <# What "blender --version" prints; "" when the exe does not answer within 10 seconds. #>
    param([string]$Exe)
    $output = [System.IO.Path]::GetTempFileName()
    $errors = "$output.err"
    try {
        $process = Start-Process -FilePath $Exe -ArgumentList "--version" -NoNewWindow -PassThru `
            -RedirectStandardOutput $output -RedirectStandardError $errors -ErrorAction Stop
        if (-not $process.WaitForExit(10000)) {
            try { $process.Kill() } catch { }
            return ""
        }
        return [string](Get-Content -LiteralPath $output -Raw -ErrorAction SilentlyContinue)
    }
    catch {
        return ""
    }
    finally {
        Remove-Item -LiteralPath $output -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $errors -Force -ErrorAction SilentlyContinue
    }
}

function ConvertFrom-BlenderVersion {
    <# The version in "Blender 5.2.4 / build ..." as "5.2.4" (a missing patch number counts as 0); "" without one. #>
    param([string]$Text)
    $match = [regex]::Match([string]$Text, '(?im)^\s*Blender\s+(\d+)\.(\d+)(?:\.(\d+))?')
    if (-not $match.Success) { return "" }
    $patch = "0"
    if ($match.Groups[3].Success) { $patch = $match.Groups[3].Value }
    return "$($match.Groups[1].Value).$($match.Groups[2].Value).$patch"
}

function Get-SteamLibraryFolders {
    <# The library folders of a Steam install, from steamapps\libraryfolders.vdf; without the install folder itself. #>
    param([string]$SteamRoot)
    $folders = @()
    if (-not $SteamRoot) { return $folders }
    $file = Join-Path $SteamRoot "steamapps\libraryfolders.vdf"
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { return $folders }
    $text = ""
    try {
        $text = Get-Content -LiteralPath $file -Raw -Encoding UTF8
    }
    catch {
        return $folders
    }
    foreach ($match in [regex]::Matches([string]$text, '(?m)^\s*"path"\s+"([^"]*)"')) {
        $folder = $match.Groups[1].Value -replace '\\\\', '\'
        if ($folder) { $folders += $folder }
    }
    return $folders
}

function Get-SearchPlaces {
    <# Where Find-Blender52 looks on this machine: Program Files, Steam, the .blend command and PATH. #>
    $installRoots = @()
    foreach ($base in @($env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:ProgramW6432)) {
        if ($base -and ($installRoots -notcontains $base)) { $installRoots += $base }
    }
    $steamRoots = @()
    foreach ($base in @(${env:ProgramFiles(x86)}, $env:ProgramFiles)) {
        if ($base) { $steamRoots += (Join-Path $base "Steam") }
    }
    foreach ($steam in @(
        (Get-RegistryText "HKCU:\Software\Valve\Steam" "SteamPath"),
        (Get-RegistryText "HKLM:\SOFTWARE\Valve\Steam" "InstallPath"),
        (Get-RegistryText "HKLM:\SOFTWARE\WOW6432Node\Valve\Steam" "InstallPath")
    )) {
        if ($steam -and ($steamRoots -notcontains $steam)) { $steamRoots += $steam }
    }
    $pathFolders = @()
    foreach ($folder in ([string]$env:PATH -split ";")) {
        if ($folder.Trim()) { $pathFolders += $folder.Trim() }
    }
    return @{
        InstallRoots = $installRoots
        SteamRoots = $steamRoots
        BlendCommand = Get-BlendFileCommand
        PathFolders = $pathFolders
    }
}

function Find-Blender52 {
    <# The newest Blender 5.2 among the places; Rejected lists what was there but not taken. #>
    param(
        [hashtable]$Places = $null,
        [scriptblock]$VersionOf = $null
    )
    if (-not $Places) { $Places = Get-SearchPlaces }
    if (-not $VersionOf) { $VersionOf = { param($Exe) Get-BlenderVersionOutput $Exe } }

    $candidates = @()
    foreach ($root in @($Places.InstallRoots)) {
        if ($root) {
            $candidates += [pscustomobject]@{
                Exe = Join-Path ([string]$root) "Blender Foundation\Blender 5.2\blender.exe"
                Source = "the standard Blender folder"
            }
        }
    }
    foreach ($root in @($Places.SteamRoots)) {
        if (-not $root) { continue }
        foreach ($steamRoot in @($root) + @(Get-SteamLibraryFolders $root)) {
            $candidates += [pscustomobject]@{
                Exe = Join-Path $steamRoot "steamapps\common\Blender\blender.exe"
                Source = "the Steam folder"
            }
        }
    }
    $registered = Resolve-BlenderLauncher (Get-CommandExecutable ([string]$Places.BlendCommand))
    if ($registered) {
        $candidates += [pscustomobject]@{ Exe = $registered; Source = "the .blend file association" }
    }
    foreach ($folder in @($Places.PathFolders)) {
        $clean = ([string]$folder).Trim().Trim('"')
        if ($clean) {
            $candidates += [pscustomobject]@{ Exe = (Join-Path $clean "blender.exe"); Source = "PATH" }
        }
    }

    $rejected = @()
    $seen = @{}
    $best = $null
    foreach ($candidate in $candidates) {
        try {
            $exe = [System.IO.Path]::GetFullPath($candidate.Exe)
        }
        catch {
            continue
        }
        $key = $exe.ToLowerInvariant()
        if ($seen.ContainsKey($key)) { continue }
        $seen[$key] = $true
        if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) { continue }
        $version = ""
        try { $version = ConvertFrom-BlenderVersion ([string](& $VersionOf $exe)) }
        catch { $version = "" }
        if (-not $version) {
            $rejected += "$exe (no Blender version)"
            continue
        }
        $parsed = [version]$version
        if (($parsed.Major -ne 5) -or ($parsed.Minor -ne 2)) {
            $rejected += "$exe (Blender $version)"
            continue
        }
        if (($null -eq $best) -or ($parsed -gt [version]$best.Version)) {
            $best = [pscustomobject]@{ Path = $exe; Version = $version; Source = $candidate.Source }
        }
    }
    if ($null -eq $best) {
        return (New-BlenderResult -Rejected $rejected)
    }
    return (New-BlenderResult -Path $best.Path -Version $best.Version -Source $best.Source -Rejected $rejected)
}

function Resolve-GivenBlender {
    <# An explicit path, used as given: it wins when it is a file, otherwise Problem says why it is not usable. #>
    param(
        [string]$Value,
        [string]$Source
    )
    $path = $Value.Trim().Trim('"')
    if (-not $path) {
        return (New-BlenderResult -Source $Source -Explicit $true -Problem "empty")
    }
    if (Test-Path -LiteralPath $path -PathType Leaf) {
        return (New-BlenderResult -Path (Resolve-Path -LiteralPath $path).Path -Source $Source -Explicit $true)
    }
    if (Test-Path -LiteralPath $path -PathType Container) {
        return (New-BlenderResult -Source $Source -Explicit $true -Problem "folder" -Missing $path)
    }
    return (New-BlenderResult -Source $Source -Explicit $true -Problem "missing" -Missing $path)
}

function Resolve-KittensBlender {
    <# The Blender install.ps1 uses: -Blender, else KITTENS_BLENDER, else the settings file, else the search. #>
    param(
        [string]$Blender = "",
        [string]$Environment = "",
        [string]$SettingsFile = "",
        [hashtable]$Places = $null,
        [scriptblock]$VersionOf = $null
    )
    if ($Blender -and $Blender.Trim()) { return (Resolve-GivenBlender $Blender "-Blender") }
    if ($Environment -and $Environment.Trim()) { return (Resolve-GivenBlender $Environment "KITTENS_BLENDER") }
    if ($SettingsFile -and (Test-Path -LiteralPath $SettingsFile -PathType Leaf)) {
        $settings = $null
        $text = ""
        try {
            $text = [string](Get-Content -LiteralPath $SettingsFile -Raw -Encoding UTF8)
            if ($text.Trim()) { $settings = $text | ConvertFrom-Json }
        }
        catch {
            throw "Cannot read settings file ${SettingsFile}: $($_.Exception.Message)"
        }
        # PowerShell 7 unrolls a one-item JSON list into the item, so the text itself must start with '{'.
        $isObject = $text.TrimStart([char]0xFEFF).TrimStart().StartsWith("{")
        if (($null -ne $settings) -and
            (($settings -isnot [System.Management.Automation.PSCustomObject]) -or (-not $isObject))) {
            throw "Settings file ${SettingsFile} must hold a JSON object"
        }
        $value = $null
        if ($settings) { $value = $settings.blender }
        if (($null -ne $value) -and ($value -isnot [string])) {
            throw "Settings file ${SettingsFile}: 'blender' must be text"
        }
        if ($value -and $value.Trim()) {
            $name = Split-Path -Leaf $SettingsFile
            $found = Resolve-GivenBlender $value $name
            $found.SettingsFile = $name
            return $found
        }
    }
    $found = Find-Blender52 -Places $Places -VersionOf $VersionOf
    if ($SettingsFile) { $found.SettingsFile = Split-Path -Leaf $SettingsFile }
    return $found
}

function Get-BlenderProblemMessage {
    <# The text install.ps1 prints when no Blender could be used; "" when Path is set. #>
    param($Result)
    if ($Result.Path) { return "" }
    $lines = @()
    if ($Result.Explicit) {
        $source = $Result.Source
        switch ($Result.Problem) {
            "empty" { $lines += "The Blender path from $source is empty." }
            "folder" { $lines += "The Blender path from $source is a folder, not blender.exe: $($Result.Missing)" }
            default { $lines += "The Blender path from $source does not exist: $($Result.Missing)" }
        }
        if ($Result.Source -in @("-Blender", "KITTENS_BLENDER")) {
            $lines += "Fix that path, or name Blender in one of these ways:"
        }
        else {
            $lines += ('Fix that path, or empty "blender" in {0} to let the installer search:' -f $Result.Source)
        }
    }
    else {
        $lines += ("Blender 5.2 not found. Looked in the standard Blender folder " +
            "(Program Files\Blender Foundation\Blender 5.2), the Steam folders " +
            "(steamapps\common\Blender), the .blend file association and PATH.")
        if (@($Result.Rejected).Count -gt 0) {
            $lines += "Found but not used:"
            foreach ($entry in @($Result.Rejected)) { $lines += "  $entry" }
        }
        $lines += "Give the path in one of these ways:"
    }
    $lines += '  .\install.ps1 -Blender "C:\path\to\blender.exe"'
    $lines += '  $env:KITTENS_BLENDER = "C:\path\to\blender.exe"'
    $settingsName = $Result.SettingsFile
    if (-not $settingsName) { $settingsName = "modeler.local.json" }
    $lines += ('  "blender": "C:/path/to/blender.exe" in {0}' -f $settingsName)
    return ($lines -join [Environment]::NewLine)
}
