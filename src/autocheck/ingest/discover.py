"""PDF discovery — the ingest entry point.

``discover_pdfs`` accepts a single PDF, a directory, or a ``.zip`` and returns
absolute, stably-sorted paths to every ``*.pdf`` it can reach, recursing into
subdirectories and into zip archives (nested zips included).

Originals are NEVER modified. Zip contents are extracted into a temp directory
under the session scratchpad so downstream layers get real filesystem paths.
"""

from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path

# Scratchpad root for zip extraction — never write next to the originals.
_SCRATCH_ROOT = Path(
    "/tmp/claude-0/-home-user-AutoCheck/42748eeb-0eee-5c43-b960-d54c30edda6d/scratchpad"
)


def _extract_dir() -> Path:
    base = _SCRATCH_ROOT / "autocheck_zips"
    base.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="zip_", dir=str(base)))


def _is_pdf(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() == ".pdf"


def _is_zip(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() == ".zip"


def _collect_from_dir(directory: Path, out: list[Path]) -> None:
    for p in directory.rglob("*"):
        if _is_pdf(p):
            out.append(p.resolve())
        elif _is_zip(p):
            _collect_from_zip(p, out)


def _collect_from_zip(zip_path: Path, out: list[Path]) -> None:
    dest = _extract_dir()
    try:
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(dest)
    except zipfile.BadZipFile:
        return
    # The extracted tree may itself hold pdfs and nested zips.
    _collect_from_dir(dest, out)


def discover_pdfs(path) -> list[Path]:
    """Return absolute paths to every PDF reachable from ``path``.

    ``path`` may be a PDF file, a directory (searched recursively), or a ``.zip``
    (extracted to a scratch temp dir, then searched recursively — nested zips
    included). Results are de-duplicated and stably sorted by path string.
    Originals are never mutated.
    """
    root = Path(path)
    found: list[Path] = []

    if not root.exists():
        raise FileNotFoundError(f"discover_pdfs: path does not exist: {root}")

    if _is_pdf(root):
        found.append(root.resolve())
    elif _is_zip(root):
        _collect_from_zip(root, found)
    elif root.is_dir():
        _collect_from_dir(root, found)
    else:
        raise ValueError(f"discover_pdfs: not a pdf, dir, or zip: {root}")

    # De-dup while keeping absolute paths, then stable sort.
    unique = sorted({p.resolve() for p in found}, key=lambda p: str(p))
    return unique
