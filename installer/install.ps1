<#
    AutoCheck installer for Windows.

    Brings in every prerequisite and leaves a shortcut on the Desktop:
        1. Python 3.11+            (via winget, if missing)
        2. Tesseract OCR           (via winget, if missing) - REQUIRED: without it
                                   vector-only drawings cannot be read at all
        3. The autocheck package   (pip install, into a private virtual env so it
                                   cannot collide with anything else on the PC)
        4. Desktop shortcut        -> the AutoCheck window, with an icon

    Run by double-clicking "Install AutoCheck.bat" (which calls this).
    Nothing here needs Administrator unless Python itself has to be installed.
#>

[CmdletBinding()]
param(
    # Where AutoCheck itself gets installed.
    [string]$InstallDir = "$env:LOCALAPPDATA\AutoCheck",
    # Skip creating the Desktop shortcut.
    [switch]$NoShortcut
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot

function Write-Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    $msg" -ForegroundColor Green }
function Write-Warn2($msg){ Write-Host "    $msg" -ForegroundColor Yellow }

Write-Host "======================================================"
Write-Host " AutoCheck installer"
Write-Host " Checks AutoCAD drawings for BOM / title-block errors."
Write-Host "======================================================"

# --------------------------------------------------------------------------- #
# 1. Python
# --------------------------------------------------------------------------- #
Write-Step "Checking for Python 3.11 or newer"

function Get-PythonExe {
    foreach ($candidate in @("py -3.13", "py -3.12", "py -3.11", "python")) {
        $parts = $candidate.Split(" ")
        $exe = $parts[0]
        $argv = if ($parts.Length -gt 1) { $parts[1..($parts.Length - 1)] } else { @() }
        try {
            $v = & $exe @argv -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $v) {
                $parsed = [version]$v
                if ($parsed -ge [version]"3.11") { return ,@($exe, $argv) }
            }
        } catch { }
    }
    return $null
}

$py = Get-PythonExe
if ($null -eq $py) {
    Write-Warn2 "Python 3.11+ not found. Installing it with winget..."
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw ("Python 3.11+ is required and winget is not available on this PC.`n" +
               "Install Python from https://www.python.org/downloads/ " +
               "(tick 'Add python.exe to PATH'), then run this installer again.")
    }
    winget install --id Python.Python.3.12 --source winget `
        --accept-package-agreements --accept-source-agreements --silent
    $wingetRc = $LASTEXITCODE
    if ($wingetRc -ne 0) {
        # Do NOT fall through to "not on PATH yet" — that sends the user down the
        # wrong path when the install never actually happened.
        throw ("Installing Python with winget failed (exit code $wingetRc).`n" +
               "This usually means no network, or company policy blocks winget.`n" +
               "Install Python manually from https://www.python.org/downloads/ " +
               "(tick 'Add python.exe to PATH'), then run this installer again.")
    }
    # PATH in this session will not see it yet; refresh from the registry.
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [System.Environment]::GetEnvironmentVariable("Path", "User")
    $py = Get-PythonExe
    if ($null -eq $py) {
        throw ("Python was installed but is not on PATH yet. " +
               "Close this window, open a new one, and run the installer again.")
    }
}
$PyExe, $PyArgs = $py
Write-Ok ("Using Python: " + (& $PyExe @PyArgs -c "import sys; print(sys.executable)"))

# Tkinter ships with the python.org build; check rather than assume.
& $PyExe @PyArgs -c "import tkinter" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw ("This Python has no Tkinter, so the AutoCheck window cannot run.`n" +
           "Reinstall Python from https://www.python.org/downloads/ using the " +
           "default options (Tkinter is included), then run this installer again.")
}
Write-Ok "Tkinter present (needed for the AutoCheck window)."

# --------------------------------------------------------------------------- #
# 2. Tesseract OCR
# --------------------------------------------------------------------------- #
Write-Step "Checking for Tesseract OCR"
$tess = Get-Command tesseract -ErrorAction SilentlyContinue
if (-not $tess) {
    $common = @(
        "$env:ProgramFiles\Tesseract-OCR\tesseract.exe",
        "${env:ProgramFiles(x86)}\Tesseract-OCR\tesseract.exe",
        "$env:LOCALAPPDATA\Programs\Tesseract-OCR\tesseract.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($common) {
        $tess = $common
        $tessDir = Split-Path -Parent $common
        # Put it on PATH for this user so pytesseract can find it later.
        $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
        if ($userPath -notlike "*$tessDir*") {
            [Environment]::SetEnvironmentVariable("Path", "$userPath;$tessDir", "User")
        }
        $env:Path += ";$tessDir"
    }
}
if (-not $tess) {
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Write-Warn2 "Tesseract not found. Installing it with winget..."
        # Try a per-user install FIRST: the default location is Program Files,
        # which needs Administrator, and this tool targets non-admin shop
        # accounts. Fall back to the default scope if the package does not
        # support user scope.
        winget install --id UB-Mannheim.TesseractOCR --source winget `
            --scope user --accept-package-agreements --accept-source-agreements --silent
        if ($LASTEXITCODE -ne 0) {
            Write-Warn2 "Per-user install unavailable; trying the default location (may prompt for Administrator)..."
            winget install --id UB-Mannheim.TesseractOCR --source winget `
                --accept-package-agreements --accept-source-agreements --silent
        }
        $tessRc = $LASTEXITCODE
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                    [System.Environment]::GetEnvironmentVariable("Path", "User")
        foreach ($d in @("$env:ProgramFiles\Tesseract-OCR",
                         "${env:ProgramFiles(x86)}\Tesseract-OCR",
                         "$env:LOCALAPPDATA\Programs\Tesseract-OCR")) {
            if (Test-Path "$d\tesseract.exe") { $env:Path += ";$d" }
        }
        $tess = Get-Command tesseract -ErrorAction SilentlyContinue
        if (-not $tess -and $tessRc -ne 0) {
            Write-Warn2 "winget could not install Tesseract (exit code $tessRc)."
        }
    }
}
if ($tess) {
    Write-Ok "Tesseract OCR found."
} else {
    # Not fatal: AutoCheck still runs, but it cannot read vector-only drawings,
    # and those are exactly the ones that hide errors. Be loud about it.
    Write-Warn2 ("Tesseract OCR was NOT installed.")
    Write-Warn2 ("AutoCheck will still run, but drawings whose text is drawn as")
    Write-Warn2 ("line geometry cannot be read. Those sheets will come back as")
    Write-Warn2 ("NEEDS REVIEW instead of being checked. Install it from:")
    Write-Warn2 ("  https://github.com/UB-Mannheim/tesseract/wiki")
}

# --------------------------------------------------------------------------- #
# 3. AutoCheck itself (isolated virtual environment)
# --------------------------------------------------------------------------- #
Write-Step "Installing AutoCheck into $InstallDir"
$VenvDir = Join-Path $InstallDir "venv"
if (-not (Test-Path $InstallDir)) { New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null }
if (-not (Test-Path $VenvDir)) {
    & $PyExe @PyArgs -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) {
        throw ("Could not create the AutoCheck environment in $VenvDir " +
               "(exit code $LASTEXITCODE).`n" +
               "Antivirus software or a full/restricted disk is the usual cause. " +
               "Check there is free space and try again.")
    }
}
$VenvPy  = Join-Path $VenvDir "Scripts\python.exe"
$VenvGui = Join-Path $VenvDir "Scripts\autocheck-gui.exe"
if (-not (Test-Path $VenvPy)) {
    throw ("The AutoCheck environment is incomplete - $VenvPy is missing.`n" +
           "Delete the folder $InstallDir and run this installer again.")
}

& $VenvPy -m pip install --upgrade pip --quiet
& $VenvPy -m pip install --upgrade "$RepoRoot" --quiet
if ($LASTEXITCODE -ne 0) { throw "Installing the autocheck package failed." }
Write-Ok "AutoCheck installed."

# Copy the sample job file somewhere the user can find and edit it.
$JobsDir = Join-Path $InstallDir "jobs"
if (-not (Test-Path $JobsDir)) { New-Item -ItemType Directory -Path $JobsDir -Force | Out-Null }
Get-ChildItem -Path (Join-Path $RepoRoot "corpus") -Filter "job*.yaml" -ErrorAction SilentlyContinue |
    ForEach-Object { Copy-Item $_.FullName -Destination $JobsDir -Force }
Write-Ok "Sample job file(s) copied to $JobsDir"

# Smoke test: the rules must load, or the install is not usable.
& $VenvPy -m autocheck.cli rules test
if ($LASTEXITCODE -ne 0) { throw "AutoCheck installed but its rules failed to load." }

# --------------------------------------------------------------------------- #
# 4. Desktop shortcut
# --------------------------------------------------------------------------- #
if (-not $NoShortcut) {
    Write-Step "Creating the Desktop shortcut"
    $Desktop  = [Environment]::GetFolderPath("Desktop")
    $LinkPath = Join-Path $Desktop "AutoCheck.lnk"
    $IconSrc  = Join-Path $PSScriptRoot "autocheck.ico"
    $IconDst  = Join-Path $InstallDir "autocheck.ico"
    if (Test-Path $IconSrc) { Copy-Item $IconSrc $IconDst -Force }

    $shell = New-Object -ComObject WScript.Shell
    $sc = $shell.CreateShortcut($LinkPath)
    if (Test-Path $VenvGui) {
        # Preferred: the windowed launcher, so no black console window appears.
        $sc.TargetPath = $VenvGui
    } else {
        $sc.TargetPath = (Join-Path $VenvDir "Scripts\pythonw.exe")
        $sc.Arguments  = "-m autocheck.gui"
    }
    $sc.WorkingDirectory = $InstallDir
    $sc.Description = "Check AutoCAD drawings for BOM and title-block errors"
    if (Test-Path $IconDst) { $sc.IconLocation = $IconDst }
    $sc.Save()
    Write-Ok "Shortcut created: $LinkPath"
}

Write-Host "`n======================================================" -ForegroundColor Green
Write-Host " Done. Double-click AutoCheck on your Desktop to start." -ForegroundColor Green
Write-Host "======================================================" -ForegroundColor Green
if (-not $tess) {
    Write-Host " Reminder: Tesseract OCR is missing - see the warning above." -ForegroundColor Yellow
}
