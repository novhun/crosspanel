<# :
@echo off
setlocal
set "CP_ROOT=%~dp0"
set "CP_ARGS=%*"
powershell -NoProfile -ExecutionPolicy Bypass -Command "& ([ScriptBlock]::Create((Get-Content -LiteralPath '%~f0' -Raw)))"
exit /b %ERRORLEVEL%
#>

# ==============================================================================
# CrossPanel Version Manager & Feature History Generator (Windows)
# Synchronizes and bumps CrossPanel's semantic version (X.Y.Z) across:
#   - backend/app/core/config.py   (Settings.VERSION - API, CLI, logs)
#   - frontend/src/routes/about.tsx (About page version pill)
#   - desktop.py                   (Desktop info & About dialog)
#
# Generates release history (new features, why updated, fixes) into:
#   - version_feature/v<VERSION>.md
#   - version_feature/HISTORY.md
# Uses Antigravity CLI (`agy`) when available, or falls back to Python analyzer
# (zero external dependencies) when no AI CLI is present on the current OS.
# ==============================================================================

$ErrorActionPreference = 'Stop'

$RootDir = $env:CP_ROOT.TrimEnd('\', '/')
$ConfigFile = Join-Path $RootDir 'backend\app\core\config.py'
$AboutFile = Join-Path $RootDir 'frontend\src\routes\about.tsx'
$DesktopFile = Join-Path $RootDir 'desktop.py'
$NotesScript = Join-Path $RootDir 'scripts\version_notes.py'
$FeatureDir = Join-Path $RootDir 'version_feature'

function Show-Usage {
@'
CrossPanel Version Manager & Feature History Generator

Usage:
  version.cmd [action] [options]

Actions:
  (none)            Interactive menu (or 'patch' when non-interactive)
  show | current    Display current version across tracked files
  notes | changelog Generate release history for the current version only
  patch             Increment patch version (X.Y.Z -> X.Y.(Z+1))
  minor             Increment minor version (X.Y.Z -> X.(Y+1).0)
  major             Increment major version (X.Y.Z -> (X+1).0.0)
  X.Y.Z | vX.Y.Z    Set an explicit semantic version

Options:
  --ai <mode>       Release notes generator: auto (default: agy -> python),
                    agy, python, or none
  --no-notes        Skip saving release history to version_feature/
  -m, --note <text> Optional note explaining why this update/fix was made
  -n, --dry-run     Show what would change without editing files
  -c, --commit      Stage updated files (+ version_feature/) and commit
  -t, --tag         Create annotated git tag v<version>
  -p, --push        Push commit and/or tag to origin (requires --commit or --tag)
  -h, --help        Show this help message

Examples:
  version.cmd patch
  version.cmd minor -m "Add Windows native installers and AI support" --commit --tag
  version.cmd patch --ai python
  version.cmd notes
  version.cmd 2.0.0 --dry-run
'@ | Write-Host
}

function Fail([string]$Message) {
    Write-Host "Error: $Message" -ForegroundColor Red
    exit 1
}

function Get-CurrentVersion {
    if (-not (Test-Path -LiteralPath $ConfigFile)) {
        Fail "Config file not found: $ConfigFile"
    }
    $content = [System.IO.File]::ReadAllText($ConfigFile)
    $m = [regex]::Match($content, '(?m)^[ \t]*VERSION:[ \t]*str[ \t]*=[ \t]*"(\d+\.\d+\.\d+)"')
    if (-not $m.Success) {
        Fail "Could not parse VERSION from $ConfigFile"
    }
    return $m.Groups[1].Value
}

function Get-BumpedVersion([string]$Current, [string]$Kind) {
    $parts = $Current.Split('.')
    $maj = [int]$parts[0]
    $min = [int]$parts[1]
    $pat = [int]$parts[2]
    switch ($Kind) {
        'patch' { return "$maj.$min.$($pat + 1)" }
        'minor' { return "$maj.$($min + 1).0" }
        'major' { return "$($maj + 1).0.0" }
        default { Fail "Unknown bump type: $Kind" }
    }
}

function Find-CommandPath([string]$Name) {
    try {
        $found = & where.exe $Name 2>$null | Select-Object -First 1
        if ($found -and (Test-Path -LiteralPath $found)) {
            return [string]$found
        }
    } catch { }
    try {
        $cmd = Get-Command $Name -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source) {
            return [string]$cmd.Source
        }
    } catch { }
    return $null
}

function Find-Python {
    $venvPy = Join-Path $RootDir 'backend\venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $venvPy) {
        return @{ Exe = $venvPy; Prefix = @() }
    }
    $pySrc = Find-CommandPath 'python'
    if ($pySrc -and ($pySrc -notlike '*\WindowsApps\*')) {
        return @{ Exe = $pySrc; Prefix = @() }
    }
    $py3Src = Find-CommandPath 'python3'
    if ($py3Src -and ($py3Src -notlike '*\WindowsApps\*')) {
        return @{ Exe = $py3Src; Prefix = @() }
    }
    $pyLauncher = Find-CommandPath 'py'
    if ($pyLauncher) {
        return @{ Exe = $pyLauncher; Prefix = @('-3') }
    }
    return $null
}

function Show-Versions {
    $cfgVer = Get-CurrentVersion
    Write-Host "CrossPanel Version: " -NoNewline
    Write-Host "v$cfgVer" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "Tracked files:"
    Write-Host "  - backend/app/core/config.py   : v$cfgVer"

    if (Test-Path -LiteralPath $AboutFile) {
        $text = [System.IO.File]::ReadAllText($AboutFile)
        $m = [regex]::Match($text, '<Pill\s+tone="muted">v(\d+\.\d+\.\d+)</Pill>')
        $v = if ($m.Success) { "v$($m.Groups[1].Value)" } else { 'not found' }
        Write-Host "  - frontend/src/routes/about.tsx: $v"
    }

    if (Test-Path -LiteralPath $DesktopFile) {
        $text = [System.IO.File]::ReadAllText($DesktopFile)
        $m1 = [regex]::Match($text, '(?m)^[ \t]*"version":[ \t]*"(\d+\.\d+\.\d+)"')
        $m2 = [regex]::Match($text, '(?m)^[ \t]*"Version:[ \t]*(\d+\.\d+\.\d+)')
        $v1 = if ($m1.Success) { "v$($m1.Groups[1].Value)" } else { 'not found' }
        $v2 = if ($m2.Success) { "v$($m2.Groups[1].Value)" } else { 'not found' }
        Write-Host "  - desktop.py (desktop info)    : $v1"
        Write-Host "  - desktop.py (about dialog)    : $v2"
    }

    if (Test-Path -LiteralPath $FeatureDir) {
        $histFiles = @(Get-ChildItem -LiteralPath $FeatureDir -Filter 'v*.md' -File -ErrorAction SilentlyContinue)
        Write-Host ""
        Write-Host "Release history (version_feature/): $($histFiles.Count) version file(s)"
    }

    $agyPath = Find-CommandPath 'agy'
    $pyExec = Find-Python
    Write-Host "Notes generator:"
    if ($agyPath) {
        Write-Host "  - AI CLI   : " -NoNewline
        Write-Host "available" -ForegroundColor Green -NoNewline
        Write-Host " ($agyPath)"
    } else {
        Write-Host "  - AI CLI   : " -NoNewline
        Write-Host "not installed" -ForegroundColor Yellow -NoNewline
        Write-Host " (will fall back to Python analyzer)"
    }
    if ($pyExec) {
        Write-Host "  - Python   : " -NoNewline
        Write-Host "available" -ForegroundColor Green -NoNewline
        Write-Host " ($($pyExec.Exe))"
    } else {
        Write-Host "  - Python   : " -NoNewline
        Write-Host "not installed" -ForegroundColor Yellow -NoNewline
        Write-Host " (will use PowerShell fallback)"
    }
}

function Update-FileRegex([string]$Path, [string]$Pattern, [string]$Replacement) {
    $orig = [System.IO.File]::ReadAllText($Path)
    $updated = [regex]::Replace($orig, $Pattern, $Replacement)
    if ($updated -ceq $orig) {
        return $false
    }
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $updated, $utf8NoBom)
    return $true
}

function Invoke-ReleaseNotes([string]$OldVer, [string]$NewVer, [string]$BumpType) {
    if ($AiMode -eq 'none') {
        return
    }

    $pyExec = Find-Python
    if ($pyExec -and (Test-Path -LiteralPath $NotesScript)) {
        $pyExe = $pyExec.Exe
        $pyArgs = @()
        if ($pyExec.Prefix.Count -gt 0) {
            $pyArgs += $pyExec.Prefix
        }
        $pyArgs += @(
            $NotesScript,
            '--root', $RootDir,
            '--old-version', $OldVer,
            '--new-version', $NewVer,
            '--bump-type', $BumpType,
            '--ai', $AiMode
        )
        if ($UserNote -ne '') {
            $pyArgs += @('--note', $UserNote)
        }
        if ($DryRun) {
            $pyArgs += '--dry-run'
        }
        & $pyExe @pyArgs
        if ($LASTEXITCODE -ne 0) {
            Fail "Release notes generator exited with code $LASTEXITCODE"
        }
        return
    }

    # Pure PowerShell fallback when Python is not installed on the current OS
    $today = Get-Date -Format 'yyyy-MM-dd'
    if ($DryRun) {
        Write-Host "  [dry-run] Would write: version_feature/v$NewVer.md (PowerShell fallback)" -ForegroundColor Yellow
        Write-Host '  [dry-run] Would update: version_feature/HISTORY.md' -ForegroundColor Yellow
        return
    }

    if (-not (Test-Path -LiteralPath $FeatureDir)) {
        New-Item -ItemType Directory -Path $FeatureDir -Force | Out-Null
    }

    $gitLog = ''
    if (Get-Command git -ErrorAction SilentlyContinue) {
        $gitLog = (& git -C $RootDir log -n 20 --pretty=format:'- `%h` (%ad) -- %s' --date=short 2>$null) -join "`n"
    }

    $aiBody = ''
    $genLabel = 'powershell-fallback'
    $agyExe = Find-CommandPath 'agy'
    if (($AiMode -eq 'auto' -or $AiMode -eq 'agy') -and $agyExe) {
        Write-Host "  [ai] Running Antigravity CLI (agy) to generate v$NewVer release notes..." -ForegroundColor Cyan
        $prompt = "Write concise Markdown release notes for CrossPanel v$NewVer (from v$OldVer, $BumpType) with sections '## Summary', '## What's New & Features', and '## Why Updated & Fixes' based only on the commits provided on stdin."
        $stdinData = "Author note: $UserNote`n`nCommits:`n$gitLog`n"
        try {
            $sw = [System.Diagnostics.Stopwatch]::StartNew()
            $aiOut = ($stdinData | & $agyExe -p $prompt 2>$null) -join "`n"
            $sw.Stop()
            if ($LASTEXITCODE -eq 0 -and $aiOut.Trim().Length -gt 40) {
                $aiBody = $aiOut.Trim()
                $genLabel = 'agy-cli'
                Write-Host ("  [ai] Completed via Antigravity CLI (agy) in {0:F1}s" -f $sw.Elapsed.TotalSeconds) -ForegroundColor Green
            } else {
                Write-Host '  [ai] agy CLI did not return notes -- using PowerShell git-log fallback' -ForegroundColor Yellow
            }
        } catch {
            Write-Host '  [ai] agy CLI error -- using PowerShell git-log fallback' -ForegroundColor Yellow
        }
    } elseif ($AiMode -eq 'auto' -or $AiMode -eq 'agy') {
        Write-Host '  [ai] agy CLI not found on this OS -- using PowerShell git-log fallback' -ForegroundColor Yellow
    }

    $docLines = @(
        "# CrossPanel v$NewVer",
        "",
        "> **Release Date:** $today  ",
        "> **Previous Version:** ``v$OldVer`` (``$BumpType``)  ",
        "> **Generator:** ``$genLabel``",
        ""
    )
    if ($aiBody -ne '') {
        $docLines += $aiBody
        $docLines += ""
    } else {
        $docLines += "## Summary"
        $docLines += "CrossPanel **v$NewVer** (updated from ``v$OldVer`` via ``$BumpType``)."
        $docLines += ""
        if ($UserNote -ne '') {
            $docLines += "## Why Updated & Fixes"
            $docLines += "- $UserNote"
            $docLines += ""
        }
    }
    if ($gitLog -ne '') {
        $docLines += "## Commits"
        $docLines += $gitLog
    }

    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    $notePath = Join-Path $FeatureDir "v$NewVer.md"
    [System.IO.File]::WriteAllText($notePath, ($docLines -join "`n") + "`n", $utf8NoBom)

    $histPath = Join-Path $FeatureDir 'HISTORY.md'
    if (-not (Test-Path -LiteralPath $histPath)) {
        [System.IO.File]::WriteAllText($histPath, "# CrossPanel Version & Feature History`n", $utf8NoBom)
    }
    $entry = "`n### [v$NewVer](./v$NewVer.md) -- $today`n- **Change:** ``v$OldVer`` -> ``v$NewVer`` (``$BumpType``) · **Generator:** ``$genLabel```n"
    [System.IO.File]::AppendAllText($histPath, $entry, $utf8NoBom)

    Write-Host "  [saved] version_feature/v$NewVer.md" -ForegroundColor Green
    Write-Host '  [saved] version_feature/HISTORY.md' -ForegroundColor Green
}

function Split-CliArgs([string]$Raw) {
    $tokens = New-Object System.Collections.Generic.List[string]
    if ([string]::IsNullOrWhiteSpace($Raw)) {
        return $tokens
    }
    $sb = New-Object System.Text.StringBuilder
    $inDouble = $false
    $inSingle = $false
    $hasToken = $false
    for ($idx = 0; $idx -lt $Raw.Length; $idx++) {
        $ch = $Raw[$idx]
        if ($inDouble) {
            if ($ch -eq '\' -and ($idx + 1) -lt $Raw.Length -and $Raw[$idx + 1] -eq '"') {
                [void]$sb.Append('"')
                $idx++
            } elseif ($ch -eq '"') {
                $inDouble = $false
            } else {
                [void]$sb.Append($ch)
            }
        } elseif ($inSingle) {
            if ($ch -eq "'") {
                $inSingle = $false
            } else {
                [void]$sb.Append($ch)
            }
        } else {
            if ($ch -eq '"') {
                $inDouble = $true
                $hasToken = $true
            } elseif ($ch -eq "'") {
                $inSingle = $true
                $hasToken = $true
            } elseif ([char]::IsWhiteSpace($ch)) {
                if ($hasToken) {
                    $tokens.Add($sb.ToString())
                    [void]$sb.Clear()
                    $hasToken = $false
                }
            } else {
                [void]$sb.Append($ch)
                $hasToken = $true
            }
        }
    }
    if ($hasToken) {
        $tokens.Add($sb.ToString())
    }
    return $tokens
}

$ParsedArgs = @(Split-CliArgs $env:CP_ARGS)

$Action = ''
$DryRun = $false
$DoCommit = $false
$DoTag = $false
$DoPush = $false
$AiMode = 'auto'
$UserNote = ''

for ($i = 0; $i -lt $ParsedArgs.Count; $i++) {
    $arg = [string]$ParsedArgs[$i]
    switch ($arg) {
        '-h'       { Show-Usage; exit 0 }
        '--help'   { Show-Usage; exit 0 }
        '--show'   { $Action = 'show' }
        '--no-notes' { $AiMode = 'none' }
        '--ai' {
            $i++
            if ($i -ge $ParsedArgs.Count) { Fail '--ai requires a value: auto, agy, python, or none' }
            $val = [string]$ParsedArgs[$i]
            if ($val -notin @('auto', 'agy', 'python', 'none')) {
                Fail "Invalid --ai mode '$val'. Expected: auto, agy, python, or none."
            }
            $AiMode = $val
        }
        '-m' {
            $i++
            if ($i -ge $ParsedArgs.Count) { Fail '-m requires a text argument' }
            $UserNote = [string]$ParsedArgs[$i]
        }
        '--note' {
            $i++
            if ($i -ge $ParsedArgs.Count) { Fail '--note requires a text argument' }
            $UserNote = [string]$ParsedArgs[$i]
        }
        '-n'       { $DryRun = $true }
        '--dry-run'{ $DryRun = $true }
        '-c'       { $DoCommit = $true }
        '--commit' { $DoCommit = $true }
        '-t'       { $DoTag = $true }
        '--tag'    { $DoTag = $true }
        '-p'       { $DoPush = $true }
        '--push'   { $DoPush = $true }
        default {
            if ($arg.StartsWith('--ai=')) {
                $val = $arg.Substring(5)
                if ($val -notin @('auto', 'agy', 'python', 'none')) {
                    Fail "Invalid --ai mode '$val'. Expected: auto, agy, python, or none."
                }
                $AiMode = $val
            } elseif ($arg.StartsWith('--note=')) {
                $UserNote = $arg.Substring(7)
            } elseif ($arg.StartsWith('-')) {
                Fail "Unknown option: $arg (run 'version.cmd --help' for usage)"
            } else {
                if ($Action -ne '') {
                    Fail "Unexpected extra argument: $arg"
                }
                $Action = $arg
            }
        }
    }
}

$CurrentVersion = Get-CurrentVersion

if ($Action -eq 'show' -or $Action -eq 'current') {
    Show-Versions
    exit 0
}

if ($Action -eq 'notes' -or $Action -eq 'changelog') {
    if ($AiMode -eq 'none') { $AiMode = 'auto' }
    Write-Host "Generating release history for CrossPanel v$CurrentVersion..." -ForegroundColor Cyan
    Invoke-ReleaseNotes $CurrentVersion $CurrentVersion 'notes'
    exit 0
}

if ($Action -eq '') {
    if (-not [Console]::IsInputRedirected) {
        $nextPatch = Get-BumpedVersion $CurrentVersion 'patch'
        $nextMinor = Get-BumpedVersion $CurrentVersion 'minor'
        $nextMajor = Get-BumpedVersion $CurrentVersion 'major'

        Write-Host "Current CrossPanel version: " -NoNewline
        Write-Host "v$CurrentVersion" -ForegroundColor Cyan
        Write-Host ""
        Write-Host "Select version bump:"
        Write-Host "  1) patch  ($CurrentVersion -> $nextPatch)  [default]"
        Write-Host "  2) minor  ($CurrentVersion -> $nextMinor)"
        Write-Host "  3) major  ($CurrentVersion -> $nextMajor)"
        Write-Host "  4) custom (enter X.Y.Z)"
        Write-Host "  5) notes  (generate history for v$CurrentVersion only)"
        Write-Host "  0) cancel"
        Write-Host ""
        $choice = Read-Host 'Choice [1]'
        if ([string]::IsNullOrWhiteSpace($choice)) { $choice = '1' }

        switch ($choice.Trim().ToLowerInvariant()) {
            '1'         { $Action = 'patch' }
            'patch'     { $Action = 'patch' }
            '2'         { $Action = 'minor' }
            'minor'     { $Action = 'minor' }
            '3'         { $Action = 'major' }
            'major'     { $Action = 'major' }
            '4'         { $Action = (Read-Host 'Enter new version (X.Y.Z)').Trim() }
            'custom'    { $Action = (Read-Host 'Enter new version (X.Y.Z)').Trim() }
            '5' {
                if ($UserNote -eq '') {
                    $UserNote = (Read-Host 'Optional reason/summary for this release (Enter to auto-detect)').Trim()
                }
                Invoke-ReleaseNotes $CurrentVersion $CurrentVersion 'notes'
                exit 0
            }
            'notes' {
                if ($UserNote -eq '') {
                    $UserNote = (Read-Host 'Optional reason/summary for this release (Enter to auto-detect)').Trim()
                }
                Invoke-ReleaseNotes $CurrentVersion $CurrentVersion 'notes'
                exit 0
            }
            '0'         { Write-Host 'Cancelled.'; exit 0 }
            'q'         { Write-Host 'Cancelled.'; exit 0 }
            'quit'      { Write-Host 'Cancelled.'; exit 0 }
            'cancel'    { Write-Host 'Cancelled.'; exit 0 }
            default     { Fail "Invalid choice: $choice" }
        }

        if ($AiMode -ne 'none' -and $UserNote -eq '') {
            $UserNote = (Read-Host 'Optional reason/note for why updating (Enter to auto-detect)').Trim()
        }
    } else {
        $Action = 'patch'
    }
}

$BumpType = 'custom'
if ($Action -in @('patch', 'minor', 'major')) {
    $BumpType = $Action
    $NewVersion = Get-BumpedVersion $CurrentVersion $Action
} else {
    $NewVersion = $Action -replace '^v', ''
    if ($NewVersion -notmatch '^\d+\.\d+\.\d+$') {
        Fail "Invalid version '$Action'. Expected patch, minor, major, notes, show, or semantic version X.Y.Z."
    }
}

if ($NewVersion -eq $CurrentVersion) {
    Write-Host "Version is already v$CurrentVersion. Nothing to bump." -ForegroundColor Yellow
    exit 0
}

Write-Host "CrossPanel version bump: v$CurrentVersion -> " -NoNewline
Write-Host "v$NewVersion" -ForegroundColor Green

if ($DryRun) {
    Write-Host "[dry-run] Would update:" -ForegroundColor Yellow
    if (Test-Path -LiteralPath $ConfigFile)  { Write-Host '  - backend/app/core/config.py' }
    if (Test-Path -LiteralPath $AboutFile)   { Write-Host '  - frontend/src/routes/about.tsx' }
    if (Test-Path -LiteralPath $DesktopFile) { Write-Host '  - desktop.py' }
    Invoke-ReleaseNotes $CurrentVersion $NewVersion $BumpType
    if ($DoCommit) { Write-Host "[dry-run] Would commit: chore: bump version to v$NewVersion" -ForegroundColor Yellow }
    if ($DoTag)    { Write-Host "[dry-run] Would create git tag: v$NewVersion" -ForegroundColor Yellow }
    if ($DoPush)   { Write-Host "[dry-run] Would push to origin" -ForegroundColor Yellow }
    exit 0
}

$UpdatedFiles = @()

# 1. backend/app/core/config.py
if (Update-FileRegex $ConfigFile '(?m)^([ \t]*VERSION:[ \t]*str[ \t]*=[ \t]*")\d+\.\d+\.\d+(")' "`${1}$NewVersion`${2}") {
    $UpdatedFiles += 'backend/app/core/config.py'
    Write-Host '  [updated] backend/app/core/config.py' -ForegroundColor Green
} else {
    Fail "Failed to update VERSION in $ConfigFile"
}

# 2. frontend/src/routes/about.tsx
if (Test-Path -LiteralPath $AboutFile) {
    if (Update-FileRegex $AboutFile '(<Pill\s+tone="muted">)v\d+\.\d+\.\d+(</Pill>)' "`${1}v$NewVersion`${2}") {
        $UpdatedFiles += 'frontend/src/routes/about.tsx'
        Write-Host '  [updated] frontend/src/routes/about.tsx' -ForegroundColor Green
    } else {
        Write-Host "  [skipped] frontend/src/routes/about.tsx (pattern not matched or already v$NewVersion)" -ForegroundColor Yellow
    }
}

# 3. desktop.py
if (Test-Path -LiteralPath $DesktopFile) {
    $deskChanged = $false
    if (Update-FileRegex $DesktopFile '(?m)^([ \t]*"version":[ \t]*")\d+\.\d+\.\d+(")' "`${1}$NewVersion`${2}") {
        $deskChanged = $true
    }
    if (Update-FileRegex $DesktopFile '(?m)^([ \t]*"Version:[ \t]*)\d+\.\d+\.\d+' "`${1}$NewVersion") {
        $deskChanged = $true
    }
    if ($deskChanged) {
        $UpdatedFiles += 'desktop.py'
        Write-Host '  [updated] desktop.py' -ForegroundColor Green
    } else {
        Write-Host "  [skipped] desktop.py (pattern not matched or already v$NewVersion)" -ForegroundColor Yellow
    }
}

# 4. Generate feature & fix release history in version_feature/
if ($AiMode -ne 'none') {
    Invoke-ReleaseNotes $CurrentVersion $NewVersion $BumpType
    $noteFile = Join-Path $FeatureDir "v$NewVersion.md"
    $histFile = Join-Path $FeatureDir 'HISTORY.md'
    if (Test-Path -LiteralPath $noteFile) { $UpdatedFiles += "version_feature/v$NewVersion.md" }
    if (Test-Path -LiteralPath $histFile) { $UpdatedFiles += 'version_feature/HISTORY.md' }
}

if ($DoCommit -or $DoTag -or $DoPush) {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        Fail 'git is not installed.'
    }
    & git -C $RootDir rev-parse --is-inside-work-tree *> $null
    if ($LASTEXITCODE -ne 0) {
        Fail 'Not inside a git repository.'
    }
}

if ($DoCommit) {
    & git -C $RootDir add -- @UpdatedFiles
    if ($LASTEXITCODE -ne 0) { Fail 'git add failed.' }
    & git -C $RootDir commit -m "chore: bump version to v$NewVersion"
    if ($LASTEXITCODE -ne 0) { Fail 'git commit failed.' }
    Write-Host "  [git] Committed version bump v$NewVersion" -ForegroundColor Cyan
}

if ($DoTag) {
    & git -C $RootDir rev-parse "v$NewVersion" *> $null
    if ($LASTEXITCODE -eq 0) {
        Fail "Git tag v$NewVersion already exists."
    }
    & git -C $RootDir tag -a "v$NewVersion" -m "Release v$NewVersion"
    if ($LASTEXITCODE -ne 0) { Fail 'git tag failed.' }
    Write-Host "  [git] Created tag v$NewVersion" -ForegroundColor Cyan
}

if ($DoPush) {
    if ($DoCommit) {
        & git -C $RootDir push
        if ($LASTEXITCODE -ne 0) { Fail 'git push failed.' }
    }
    if ($DoTag) {
        & git -C $RootDir push origin "v$NewVersion"
        if ($LASTEXITCODE -ne 0) { Fail 'git push tag failed.' }
    }
    if (-not $DoCommit -and -not $DoTag) {
        Write-Host 'Note: --push has no effect without --commit or --tag.' -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "Done! CrossPanel is now at v$NewVersion." -ForegroundColor Green
