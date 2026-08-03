# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec — builds a single self-contained AutoCheck executable.

Why: it removes Python itself as a prerequisite. The user copies one file and
runs it. No Python install, no winget, no PATH edits, no Administrator.

Build (on the target OS — PyInstaller does NOT cross-compile):
    pip install pyinstaller
    pyinstaller installer/AutoCheck.spec --noconfirm

Optional: set AUTOCHECK_BUNDLE_TESSERACT to a Tesseract install directory to
embed the OCR engine as well, producing a build with no external prerequisites
at all. On Windows that is typically:
    $env:AUTOCHECK_BUNDLE_TESSERACT = "C:\\Program Files\\Tesseract-OCR"
"""

import os
import sys
from pathlib import Path

# SPECPATH is provided by PyInstaller; the repo root is its parent.
REPO = Path(SPECPATH).resolve().parent          # noqa: F821
SRC = REPO / "src"

block_cipher = None

# --------------------------------------------------------------------------- #
# Data files
# --------------------------------------------------------------------------- #
# The rule definitions are YAML loaded at runtime from the package directory.
# Without this they are simply absent from the frozen app and every run fails
# with "no rules loaded" — the most likely packaging mistake, so it is first.
datas = [
    (str(SRC / "autocheck" / "rules" / "defs"), "autocheck/rules/defs"),
]

# Build stamp, written by CI (or build-exe.ps1) just before the build. It is what
# the updater compares against the published manifest, so a build without it
# simply never auto-updates rather than updating in a loop.
_build_info = REPO / "build_info.json"
if _build_info.is_file():
    datas.append((str(_build_info), "."))
    print(f"[AutoCheck.spec] Stamping build: {_build_info.read_text()[:120]}")
else:
    print("[AutoCheck.spec] No build_info.json — this build will not auto-update.")

# Sample job files, so a fresh install has something to point at.
_jobs = sorted((REPO / "corpus").glob("job*.yaml"))
if _jobs:
    datas += [(str(p), "jobs") for p in _jobs]

binaries = []

# Optionally embed Tesseract so OCR works with nothing else installed.
_tess = os.environ.get("AUTOCHECK_BUNDLE_TESSERACT")
if _tess and Path(_tess).is_dir():
    tess_dir = Path(_tess)
    exe_name = "tesseract.exe" if sys.platform.startswith("win") else "tesseract"
    tess_exe = tess_dir / exe_name
    if tess_exe.is_file():
        binaries.append((str(tess_exe), "tesseract"))
        # Language data must travel with the binary or it cannot read anything.
        for candidate in (tess_dir / "tessdata", tess_dir.parent / "tessdata"):
            if candidate.is_dir():
                datas.append((str(candidate), "tesseract/tessdata"))
                break
        # DLLs sitting next to tesseract.exe (Windows builds need these).
        for dll in tess_dir.glob("*.dll"):
            binaries.append((str(dll), "tesseract"))
        print(f"[AutoCheck.spec] Bundling Tesseract from {tess_dir}")
    else:
        print(f"[AutoCheck.spec] WARNING: {tess_exe} not found; not bundling Tesseract")

# --------------------------------------------------------------------------- #
# Imports PyInstaller cannot see by static analysis
# --------------------------------------------------------------------------- #
hiddenimports = [
    "fitz",                 # PyMuPDF
    "pymupdf",
    "pytesseract",
    "PIL", "PIL.Image",
    "yaml",
    "pydantic",
    "pydantic.deprecated.decorator",
    "tkinter", "tkinter.ttk", "tkinter.filedialog", "tkinter.messagebox",
    # Rule primitives are resolved by name from YAML, so nothing imports these
    # modules explicitly enough for static analysis to be sure of them.
    "autocheck.rules.conditions",
    "autocheck.rules.engine",
    "autocheck.rules.loader",
    "autocheck.extract.document",
    "autocheck.extract.titleblock",
    "autocheck.extract.bom",
    "autocheck.extract.ocr",
    "autocheck.ingest.discover",
    "autocheck.ingest.classify",
    "autocheck.report.writer",
    "autocheck.report.annotate",
    "autocheck.report.stamp",
    "autocheck.report.naming",
    "autocheck.report.summary_page",
    "autocheck.report.findings_json",
    "autocheck.report.run_summary",
    "autocheck.pipeline",
    "autocheck.settings",
    "autocheck.updater",
    "autocheck.version",
]

a = Analysis(                                    # noqa: F821
    [str(REPO / "installer" / "launcher.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Trim large libraries we never use; keeps the download reasonable.
    excludes=["matplotlib", "scipy", "pandas", "IPython", "notebook",
              "PyQt5", "PyQt6", "PySide2", "PySide6", "pytest"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)    # noqa: F821

_icon = REPO / "installer" / "autocheck.ico"

exe = EXE(                                       # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="AutoCheck",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    # No console window: this is a desktop app, launched from a shortcut.
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(_icon) if _icon.is_file() else None,
)
