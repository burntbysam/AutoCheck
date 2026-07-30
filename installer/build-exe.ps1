<#
    Build AutoCheck.exe on this Windows PC.

    Only needed if you want to build the executable yourself instead of using
    the one produced by CI (.github/workflows/build-windows.yml).

    Requires: Python 3.11+ on PATH.
    Optional: Tesseract installed — it will be embedded so the resulting .exe
              needs nothing at all on the target machine.

    Usage:   powershell -ExecutionPolicy Bypass -File installer\build-exe.ps1
#>

[CmdletBinding()]
param([switch]$SkipTesseract)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot

function Write-Step($m) { Write-Host "`n==> $m" -ForegroundColor Cyan }
function Write-Ok($m)   { Write-Host "    $m" -ForegroundColor Green }
function Write-Warn2($m){ Write-Host "    $m" -ForegroundColor Yellow }

Write-Step "Checking Python"
$v = python -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($LASTEXITCODE -ne 0) { throw "Python is not on PATH. Install it from https://www.python.org/downloads/" }
if ([version]$v -lt [version]"3.11") { throw "Python 3.11+ required, found $v" }
Write-Ok "Python $v"

Write-Step "Installing build requirements"
python -m pip install --upgrade pip --quiet
python -m pip install "$Repo" --quiet
if ($LASTEXITCODE -ne 0) { throw "Installing the autocheck package failed." }
python -m pip install pyinstaller --quiet
if ($LASTEXITCODE -ne 0) { throw "Installing PyInstaller failed." }
Write-Ok "Ready."

if (-not $SkipTesseract) {
    Write-Step "Looking for Tesseract to embed"
    $dirs = @("$env:ProgramFiles\Tesseract-OCR",
              "${env:ProgramFiles(x86)}\Tesseract-OCR",
              "$env:LOCALAPPDATA\Programs\Tesseract-OCR")
    $found = $dirs | Where-Object { Test-Path (Join-Path $_ "tesseract.exe") } | Select-Object -First 1
    if ($found) {
        $env:AUTOCHECK_BUNDLE_TESSERACT = $found
        Write-Ok "Embedding Tesseract from $found"
    } else {
        Write-Warn2 "Tesseract not found - building without OCR embedded."
        Write-Warn2 "The .exe will still run, but drawings whose text is drawn as"
        Write-Warn2 "line geometry will report NEEDS REVIEW unless Tesseract is"
        Write-Warn2 "installed separately on the target PC."
    }
}

Write-Step "Building AutoCheck.exe (this takes a few minutes)"
Push-Location $Repo
try {
    pyinstaller installer\AutoCheck.spec --noconfirm --distpath dist --workpath build
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed." }

    Write-Step "Self-testing the build"
    # Never ship a build that has not proved it can load its rules and check a
    # drawing: one that silently lost its rules would call everything clean.
    & .\dist\AutoCheck.exe --selftest corpus\known_good corpus\job8601.yaml
    if ($LASTEXITCODE -ne 0) { throw "The built executable failed its self-test. Do not ship it." }
    Write-Ok "Self-test passed."
} finally {
    Pop-Location
}

Write-Host "`n======================================================" -ForegroundColor Green
Write-Host " Built: $Repo\dist\AutoCheck.exe" -ForegroundColor Green
Write-Host " Install it with: installer\Install AutoCheck (portable).bat" -ForegroundColor Green
Write-Host "======================================================" -ForegroundColor Green
