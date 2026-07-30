"""Output file naming for annotated copies.

Rules (locked in CLAUDE.md > "Output naming"):
  * Clean:   ``<original name> checked by <INITIALS>.pdf``
  * Flagged: ``<original name> COMMENTS by <INITIALS>.pdf``
  * Casing: the whole appended suffix is lowercase EXCEPT the initials
    (kept verbatim) and the literal word "COMMENTS".

The original stem is preserved exactly as given (only a trailing ``.pdf``
extension, in any case, is stripped so it is not doubled).
"""

from __future__ import annotations

import os


def _strip_pdf(name: str) -> str:
    """Return ``name`` without a single trailing ``.pdf`` (any case)."""
    stem, ext = os.path.splitext(name)
    if ext.lower() == ".pdf":
        return stem
    return name


def output_name(original_name: str, is_clean: bool, initials: str) -> str:
    """Build the annotated-copy filename.

    ``original_name`` may be a bare name or include a ``.pdf`` extension; it is
    used as the stem verbatim. ``initials`` are inserted verbatim (never
    re-cased). Returns just the filename (no directory).
    """
    stem = _strip_pdf(os.path.basename(original_name))
    if is_clean:
        # suffix lowercase; initials verbatim
        return f"{stem} checked by {initials}.pdf"
    # "COMMENTS" stays uppercase; "by" lowercase; initials verbatim
    return f"{stem} COMMENTS by {initials}.pdf"
