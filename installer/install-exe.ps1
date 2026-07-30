<#
    AutoCheck portable installer (for the bundled AutoCheck.exe).

    This is the simple path. AutoCheck.exe already contains Python, PyMuPDF and
    the OCR engine, so there is nothing to download and nothing to install:

        * no Python installation
        * no winget
        * no PATH changes
        * no Administrator rights

    All this script does is copy the executable somewhere sensible, copy the
    sample job files next to it, prove the copy works, and put a shortcut on the
    Desktop.

    Run by double-clicking "Install AutoCheck (portable).bat".
#>

[CmdletBinding()]
param(
    [string]$InstallDir = "$env:LOCALAPPDATA\AutoCheck",
    [switch]$NoShortcut
)

$ErrorActionPreference = "Stop"

function Write-Step($m) { Write-Host "`n==> $m" -ForegroundColor Cyan }
function Write-Ok($m)   { Write-Host "    $m" -ForegroundColor Green }
function Write-Warn2($m){ Write-Host "    $m" -ForegroundColor Yellow }

Write-Host "======================================================"
Write-Host " AutoCheck installer (portable build)"
Write-Host " Checks AutoCAD drawings for BOM / title-block errors."
Write-Host "======================================================"

# --------------------------------------------------------------------------- #
# 1. Locate the executable
# --------------------------------------------------------------------------- #
Write-Step "Looking for AutoCheck.exe"
$candidates = @(
    (Join-Path $PSScriptRoot "AutoCheck.exe"),
    (Join-Path $PSScriptRoot "dist\AutoCheck.exe"),
    (Join-Path (Split-Path -Parent $PSScriptRoot) "dist\AutoCheck.exe")
)
$Source = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $Source) {
    throw ("AutoCheck.exe was not found next to this script.`n" +
           "Make sure you extracted the whole download and that AutoCheck.exe " +
           "sits in the same folder as this installer.")
}
Write-Ok "Found: $Source"

# --------------------------------------------------------------------------- #
# 2. Copy it into place
# --------------------------------------------------------------------------- #
Write-Step "Installing to $InstallDir"
if (-not (Test-Path $InstallDir)) {
    New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null
}
$Target = Join-Path $InstallDir "AutoCheck.exe"

# If the app is running, the copy fails with a confusing sharing violation.
$running = Get-Process -Name "AutoCheck" -ErrorAction SilentlyContinue
if ($running) {
    throw ("AutoCheck is currently running. Close the AutoCheck window and run " +
           "this installer again.")
}

try {
    Copy-Item $Source $Target -Force
} catch {
    throw ("Could not copy AutoCheck.exe into $InstallDir.`n" +
           "Antivirus software is the usual cause. Details: " + $_.Exception.Message)
}
Write-Ok "Copied AutoCheck.exe"

# Sample job files, so there is something to point the Job file box at.
$JobsDir = Join-Path $InstallDir "jobs"
if (-not (Test-Path $JobsDir)) { New-Item -ItemType Directory -Path $JobsDir -Force | Out-Null }
foreach ($dir in @((Join-Path $PSScriptRoot "jobs"),
                   (Join-Path (Split-Path -Parent $PSScriptRoot) "corpus"))) {
    if (Test-Path $dir) {
        Get-ChildItem -Path $dir -Filter "job*.yaml" -ErrorAction SilentlyContinue |
            ForEach-Object { Copy-Item $_.FullName -Destination $JobsDir -Force }
    }
}
if (Get-ChildItem $JobsDir -Filter "*.yaml" -ErrorAction SilentlyContinue) {
    Write-Ok "Sample job file(s) copied to $JobsDir"
}

# --------------------------------------------------------------------------- #
# 3. Prove the installed copy actually works
# --------------------------------------------------------------------------- #
Write-Step "Checking the installed copy"
# A build that shipped without its rules would report every drawing as clean.
# Refuse to finish the install rather than leave that on someone's Desktop.
#
# AutoCheck.exe is a GUI-subsystem binary: PowerShell does not wait for it and
# $LASTEXITCODE would be meaningless, so a broken build would "pass" this check.
# Start-Process -Wait is the only way to get its real exit code.
$stOut = New-TemporaryFile
$proc = Start-Process -FilePath $Target -ArgumentList "--selftest" `
            -Wait -PassThru -NoNewWindow -RedirectStandardOutput $stOut
$stText = (Get-Content $stOut -Raw)
Remove-Item $stOut -ErrorAction SilentlyContinue

if ($proc.ExitCode -ne 0) {
    if ($stText) { Write-Host $stText }
    throw ("The installed AutoCheck failed its self-test (exit code " +
           "$($proc.ExitCode)). The build is not usable - do not rely on it. " +
           "A copy of the report is in $env:TEMP\AutoCheck-selftest.txt. " +
           "Re-download and try again.")
}
if ($stText -match "OCR engine\s+: NOT AVAILABLE") {
    Write-Warn2 "OCR is not available in this build."
    Write-Warn2 "Drawings whose text is drawn as line geometry cannot be read;"
    Write-Warn2 "those sheets will report NEEDS REVIEW instead of being checked."
}
Write-Ok "Self-test passed."

# --------------------------------------------------------------------------- #
# 4. Desktop shortcut
# --------------------------------------------------------------------------- #
if (-not $NoShortcut) {
    Write-Step "Creating the Desktop shortcut"
    $Desktop  = [Environment]::GetFolderPath("Desktop")
    $LinkPath = Join-Path $Desktop "AutoCheck.lnk"
    $shell = New-Object -ComObject WScript.Shell
    $sc = $shell.CreateShortcut($LinkPath)
    $sc.TargetPath       = $Target
    $sc.WorkingDirectory = $InstallDir
    $sc.Description      = "Check AutoCAD drawings for BOM and title-block errors"
    $sc.IconLocation     = "$Target,0"   # the icon is baked into the executable
    $sc.Save()
    Write-Ok "Shortcut created: $LinkPath"
}

Write-Host "`n======================================================" -ForegroundColor Green
Write-Host " Done. Double-click AutoCheck on your Desktop to start." -ForegroundColor Green
Write-Host "======================================================" -ForegroundColor Green
