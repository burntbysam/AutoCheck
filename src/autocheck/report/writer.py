"""Top-level writer: annotate a COPY, stamp page 1, append summary, save.

Never modifies the original PDF - it opens the source, mutates only the
in-memory document, and saves to a NEW path in ``out_dir``. The findings JSON is
written alongside with the same stem.
"""

from __future__ import annotations

from pathlib import Path

import fitz  # PyMuPDF

from ..models import DocumentReport
from .annotate import annotate_finding
from .findings_json import write_findings_json
from .naming import output_name
from .stamp import place_stamp
from .summary_page import append_summary_page


class OutputLockedError(RuntimeError):
    """The output PDF could not be written because something else holds it open."""


# Windows refuses to replace a file that another program has open, and MuPDF
# surfaces that as a raw "FzErrorSystem: code=2: cannot remove file ...:
# Permission denied". A real 61-drawing run lost a whole drawing to this because
# the previous copy was still open in a PDF viewer.
_LOCK_HINTS = ("permission denied", "being used by another process",
               "cannot remove file", "access is denied", "errno 13")


def _looks_locked(err: Exception) -> bool:
    msg = str(err).lower()
    return isinstance(err, PermissionError) or any(h in msg for h in _LOCK_HINTS)


def _save_copy(doc, out_path: Path) -> tuple[Path, str | None]:
    """Save ``doc`` to ``out_path``, working around a locked previous copy.

    Returns (actual_path, note). Rather than losing the drawing when the old
    output is open in a viewer, the copy is written under the next free
    ``(2)``/``(3)`` name and the caller is told why.
    """
    try:
        doc.save(str(out_path), deflate=True, garbage=3)
        return out_path, None
    except Exception as e:  # noqa: BLE001 - inspected below, re-raised if unrelated
        if not _looks_locked(e):
            raise

    for n in range(2, 10):
        alt = out_path.with_name(f"{out_path.stem} ({n}){out_path.suffix}")
        if alt.exists():
            continue
        try:
            doc.save(str(alt), deflate=True, garbage=3)
            return alt, (f'"{out_path.name}" was open in another program, so this '
                         f'check was saved as "{alt.name}" instead. Close the old '
                         f"copy and delete it when you have finished with it.")
        except Exception as e:  # noqa: BLE001
            if not _looks_locked(e):
                raise

    raise OutputLockedError(
        f'Could not save "{out_path.name}" - it is open in another program '
        f"(and so are the alternative names). Close it in your PDF viewer and "
        f"run this drawing again."
    )


def write_annotated_pdf(src_pdf, document_report: DocumentReport,
                        out_dir, initials: str,
                        flatten: bool = False) -> Path:
    """Produce the annotated copy for one source PDF.

    Steps: open a copy, draw every finding's markup, place the QC stamp in empty
    space on page 1, append the findings summary page, and save with
    ``deflate=True, garbage=3``. The filename comes from ``naming.output_name``
    (clean vs flagged). Returns the output PDF Path. Also writes the findings
    JSON next to it.
    """
    src_pdf = Path(src_pdf)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(src_pdf)  # opening never mutates the file on disk
    try:
        # 1. Annotate findings on their pages (before stamping, so the stamp
        #    search avoids the fresh markup too).
        for page_report in document_report.page_reports:
            if page_report.page_no >= doc.page_count:
                continue
            page = doc[page_report.page_no]
            for finding in page_report.findings:
                annotate_finding(page, finding, flatten=flatten)

        # 2. QC stamp on page 1.
        placement = None
        if doc.page_count:
            placement = place_stamp(
                doc[0], initials=initials,
                is_clean=document_report.is_clean,
                b_count=document_report.b_count,
            )

        # 3. Appended summary page.
        append_summary_page(doc, document_report)

        # 4. Save the copy under the naming convention.
        out_name = output_name(src_pdf.name, document_report.is_clean, initials)
        out_path, save_note = _save_copy(doc, out_dir / out_name)
    finally:
        doc.close()

    # 5. Findings JSON alongside.
    json_path = out_path.with_suffix(".findings.json")
    write_findings_json(document_report, json_path)

    # Attach placement info for callers/tests that want it (non-persistent).
    write_annotated_pdf.last_placement = placement  # type: ignore[attr-defined]
    write_annotated_pdf.last_save_note = save_note  # type: ignore[attr-defined]
    return out_path
