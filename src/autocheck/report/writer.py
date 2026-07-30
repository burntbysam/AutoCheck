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
        out_path = out_dir / out_name
        doc.save(str(out_path), deflate=True, garbage=3)
    finally:
        doc.close()

    # 5. Findings JSON alongside.
    json_path = out_path.with_suffix(".findings.json")
    write_findings_json(document_report, json_path)

    # Attach placement info for callers/tests that want it (non-persistent).
    write_annotated_pdf.last_placement = placement  # type: ignore[attr-defined]
    return out_path
