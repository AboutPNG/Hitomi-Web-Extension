# Removes the Media Downloader native helper on Windows.
# Your downloaded files are never touched.
# Pass -Purge to also delete the download history.
[CmdletBinding()]
param(
    [switch]$Purge
)

$ErrorActionPreference = "Stop"

$Name = "media_downloader_host"
$LibDir = Join-Path $env:LOCALAPPDATA "media-downloader"
$StateDir = Join-Path $LibDir "state"
$RegKey = "HKCU:\Software\Mozilla\NativeMessagingHosts\$Name"

if (Test-Path $RegKey) {
    Remove-Item -Path $RegKey -Force
    Write-Host "Removed registry key $RegKey"
}

foreach ($f in @("$Name.py", "$Name.bat", "$Name.json")) {
    $p = Join-Path $LibDir $f
    if (Test-Path $p) {
        Remove-Item -Path $p -Force
        Write-Host "Removed $p"
    }
}

if ($Purge) {
    if (Test-Path $LibDir) {
        Remove-Item -Path $LibDir -Recurse -Force
        Write-Host "Removed $LibDir (including download history)"
    }
} else {
    Write-Host "Kept download history in $StateDir (run with -Purge to delete it)."
}

Write-Host "Helper removed. Remove the extension itself from about:addons."
