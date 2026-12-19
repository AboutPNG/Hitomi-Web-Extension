# Installs the Media Downloader native helper on Windows and builds
# dist\media-downloader.xpi. No Administrator privileges required.
# Works with Firefox, Zen Browser, LibreWolf, Waterfox, and Floorp.
[CmdletBinding()]
param(
    [switch]$InstallDeps,
    [switch]$Yes
)

$ErrorActionPreference = "Stop"

$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Name = "media_downloader_host"
$ExtId = "media-downloader@local"
$LibDir = Join-Path $env:LOCALAPPDATA "media-downloader"
$HostScript = Join-Path $LibDir "$Name.py"
$HostLauncher = Join-Path $LibDir "$Name.bat"
$ManifestPath = Join-Path $LibDir "$Name.json"
$RegKey = "HKCU:\Software\Mozilla\NativeMessagingHosts\$Name"
$DistDir = Join-Path $Here "dist"
$XpiPath = Join-Path $DistDir "media-downloader.xpi"

function Write-Step($msg) { Write-Host "`n$msg" -ForegroundColor White }
function Write-Ok($msg)   { Write-Host "  [OK] $msg" -ForegroundColor Green }
function Write-Warn($msg) { Write-Host "  [!]  $msg" -ForegroundColor Yellow }

function Find-Python {
    # Windows PowerShell 5.1 turns native stderr into a terminating error when
    # $ErrorActionPreference is Stop and stderr is redirected; probe quietly.
    $ErrorActionPreference = "Continue"
    $candidates = @()
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        try {
            $exe = & $pyLauncher.Source -3 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { $candidates += $exe.Trim() }
        } catch {}
    }
    foreach ($cmdName in @("python", "python3")) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -notmatch "WindowsApps") {
            $candidates += $cmd.Source
        }
    }
    # A winget/python.org install doesn't add python.exe to PATH by default.
    foreach ($base in @("$env:LOCALAPPDATA\Programs\Python", $env:ProgramFiles)) {
        if (-not $base -or -not (Test-Path $base)) { continue }
        Get-ChildItem -Path $base -Directory -Filter "Python3*" -ErrorAction SilentlyContinue |
            Sort-Object { [int]($_.Name -replace '\D', '') } -Descending |
            ForEach-Object {
                $p = Join-Path $_.FullName "python.exe"
                if (Test-Path $p) { $candidates += $p }
            }
    }
    foreach ($exe in ($candidates | Select-Object -Unique)) {
        if (-not (Test-Path $exe)) { continue }
        try {
            $ver = & $exe -c "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ver -match "^3\.") {
                return @{ Path = $exe; Version = $ver.Trim() }
            }
        } catch {}
    }
    return $null
}

function Has-Command($cmdName) {
    return $null -ne (Get-Command $cmdName -ErrorAction SilentlyContinue)
}

function Test-PythonModule($pythonExe, $module) {
    # A missing module prints a traceback to stderr; see Find-Python.
    $ErrorActionPreference = "Continue"
    & $pythonExe -c "import $module" 2>$null | Out-Null
    return $LASTEXITCODE -eq 0
}

function Try-WingetInstall($id, $label) {
    if (-not (Has-Command "winget")) {
        Write-Warn "winget is not available; please install $label manually."
        return $false
    }
    Write-Host "  Installing $label via winget ($id)..." -ForegroundColor Cyan
    & winget install --id $id --exact --source winget --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        Write-Warn "winget failed to install $label (exit code $LASTEXITCODE)."
        return $false
    }
    return $true
}

function Refresh-Path {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = @($machine, $user) -join ";"
}

Write-Step "Checking Python 3"
$Python = Find-Python
if (-not $Python) {
    Write-Warn "Python 3 not found."
    $doInstall = $InstallDeps
    if (-not $doInstall -and -not $Yes -and (Has-Command "winget")) {
        $ans = Read-Host "  Install Python 3.12 with winget now? [Y/n]"
        if ($ans -eq "" -or $ans -match "^[Yy]") { $doInstall = $true }
    }
    if ($doInstall) {
        if (Try-WingetInstall "Python.Python.3.12" "Python 3.12") {
            Refresh-Path
            $Python = Find-Python
        }
    }
}
if (-not $Python) {
    Write-Host "`nPython 3 is required. Install it from https://www.python.org/downloads/ (check 'Add python.exe to PATH') and run install.bat again." -ForegroundColor Red
    exit 1
}
Write-Ok "Python $($Python.Version) ($($Python.Path))"

Write-Step "Checking requirements"
$MissingPip = @()
$MissingWinget = @()

# yt-dlp[default] includes yt-dlp-ejs, the YouTube challenge solver deno runs.
$PyHasYtDlp = Test-PythonModule $Python.Path "yt_dlp"
if ((Has-Command "yt-dlp") -or $PyHasYtDlp) {
    Write-Ok "yt-dlp"
    if ($PyHasYtDlp -and -not (Test-PythonModule $Python.Path "yt_dlp_ejs")) {
        Write-Warn "yt-dlp-ejs missing (YouTube challenge solver; without it YouTube offers only images)"
        $MissingPip += "yt-dlp[default]"
    }
} else {
    Write-Warn "yt-dlp missing"
    $MissingPip += "yt-dlp[default]"
}

if ((Has-Command "gallery-dl") -or (Test-PythonModule $Python.Path "gallery_dl")) {
    Write-Ok "gallery-dl"
} else {
    Write-Warn "gallery-dl missing"
    $MissingPip += "gallery-dl"
}

if (Has-Command "ffmpeg") {
    Write-Ok "ffmpeg"
} else {
    Write-Warn "ffmpeg missing (needed for merging video+audio, GIF conversion, and thumbnails)"
    $MissingWinget += @{ Id = "Gyan.FFmpeg"; Label = "ffmpeg" }
}

if (Has-Command "deno") {
    Write-Ok "deno (for YouTube)"
} else {
    Write-Warn "deno missing (recommended for YouTube JS challenges)"
    $MissingWinget += @{ Id = "DenoLand.Deno"; Label = "deno" }
}

if (($MissingPip.Count -gt 0 -or $MissingWinget.Count -gt 0) -and -not $InstallDeps -and -not $Yes) {
    $ans = Read-Host "`n  Install missing tools automatically now? [Y/n]"
    if ($ans -eq "" -or $ans -match "^[Yy]") { $InstallDeps = $true }
}

if ($InstallDeps) {
    if ($MissingPip.Count -gt 0) {
        Write-Host "  Installing $($MissingPip -join ', ') via pip..." -ForegroundColor Cyan
        & $Python.Path -m pip install --user --upgrade @MissingPip
        if ($LASTEXITCODE -eq 0) {
            Write-Ok "Installed $($MissingPip -join ', ')"
            $MissingPip = @()
        } else {
            Write-Warn "pip install failed; try manually: `"$($Python.Path)`" -m pip install --user -U $($MissingPip -join ' ')"
        }
    }
    foreach ($pkg in $MissingWinget) {
        [void](Try-WingetInstall $pkg.Id $pkg.Label)
    }
    Refresh-Path
}

Write-Step "Installing the helper"
New-Item -ItemType Directory -Force -Path $LibDir | Out-Null
Copy-Item -Force -Path (Join-Path $Here "native\$Name.py") -Destination $HostScript
Write-Ok $HostScript

$BatContent = "@echo off`r`n`"$($Python.Path)`" -u `"$HostScript`" %*`r`n"
[System.IO.File]::WriteAllText($HostLauncher, $BatContent, [System.Text.Encoding]::ASCII)
Write-Ok $HostLauncher

$ManifestObj = [ordered]@{
    name               = $Name
    description        = "Runs gallery-dl and yt-dlp for the Media Downloader extension"
    path               = $HostLauncher
    type               = "stdio"
    allowed_extensions = @($ExtId)
}
$ManifestJson = $ManifestObj | ConvertTo-Json -Depth 3
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($ManifestPath, $ManifestJson, $Utf8NoBom)
Write-Ok $ManifestPath

New-Item -Path $RegKey -Force | Out-Null
Set-ItemProperty -Path $RegKey -Name "(Default)" -Value $ManifestPath
Write-Ok "Registered in $RegKey"

Write-Step "Building the extension"
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
$ZipScript = @'
import os, sys, zipfile
src, out = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for root, dirs, files in os.walk(src):
        dirs.sort()
        for f in sorted(files):
            p = os.path.join(root, f)
            z.write(p, os.path.relpath(p, src))
'@
$ZipScript | & $Python.Path -I - (Join-Path $Here "extension") $XpiPath
if ($LASTEXITCODE -ne 0) {
    Write-Host "Failed to build $XpiPath" -ForegroundColor Red
    exit 1
}
Write-Ok $XpiPath

Write-Host "`nDone. Now add the extension to your browser:" -ForegroundColor White
Write-Host @"

  Zen Browser (permanent install):
    1. Open about:config, search  xpinstall.signatures.required  and set it to false.
    2. Open about:addons, click the gear icon, choose "Install Add-on From File..."
       and pick:  $XpiPath

  Firefox (temporary, removed when Firefox restarts):
    Open about:debugging#/runtime/this-firefox, click "Load Temporary Add-on..."
    and pick:  $(Join-Path $Here "extension\manifest.json")

  Restart your browser if it was already open.
"@

if ($MissingPip.Count -gt 0 -or -not (Has-Command "ffmpeg")) {
    Write-Warn "Some tools are still missing; install them or run install.bat again with -InstallDeps."
}
exit 0
