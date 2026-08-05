"""Assemble a normalized ``Sheet`` per PDF page.

``extract_sheet`` classifies the page (text layer, template, sheet type), fills
``text_spans`` (always — native words, or OCR words on unreadable pages),
dispatches to the MAIN/FAB title-block + BOM extractors, and sets an
``extraction_confidence`` + ``extraction_notes`` that guarantee unreadable or
unrecognized sheets can never read as clean.

Confidence contract (drives the NEEDS_REVIEW threshold downstream):
  * clean native + recognized template -> 1.0
  * vector_only / raster_scan (OCR path) -> <= 0.5, note "OCR - verify manually"
  * UNKNOWN template -> <= 0.5, note "unrecognized template"
"""

from __future__ import annotations

import fitz

from ..ingest.classify import classify_sheet, classify_text_layer
from ..models import (
    BBox,
    Sheet,
    TemplateFamily,
    TextLayer,
    TextSpan,
)
from . import bom as bom_mod
from . import titleblock as tb_mod
from ..report.summary_page import SUMMARY_MARKER
from .ocr import ocr_available, ocr_page

# Any sheet at or below this reads as NEEDS_REVIEW upstream, never PASS.
REVIEW_CONFIDENCE = 0.5


def _native_text_spans(page) -> list[TextSpan]:
    spans: list[TextSpan] = []
    for w in page.get_text("words"):
        text = (w[4] or "").strip()
        if not text:
            continue
        spans.append(
            TextSpan(
                text=text,
                bbox=BBox(x0=w[0], y0=w[1], x1=w[2], y1=w[3]),
                source="native",
                confidence=1.0,
            )
        )
    return spans


# Fewer real BOM rows than this and the page is form furniture (headers and the
# signature block), not a bill of material we failed to read.
_FAB_MIN_BOM_ROWS = 5


def extract_sheet(pdf_path: str, page_no: int, page) -> Sheet:
    """Build the ``Sheet`` for a single already-open ``fitz`` page."""
    filename = pdf_path.rsplit("/", 1)[-1]
    text_layer = classify_text_layer(page)
    template, sheet_type, is_bom_sheet = classify_sheet(page, filename)

    # Is this a page AutoCheck itself appended? It quotes its own findings, so
    # left alone it gets read as a drawing and the job numbers IN THOSE FINDINGS
    # are flagged as contamination — one real error on 8601-202-I became three.
    # It is our report, not a drawing under test.
    is_report_page = False
    try:
        is_report_page = SUMMARY_MARKER in page.get_text()
    except Exception:  # noqa: BLE001
        pass

    sheet = Sheet(
        page_no=page_no,
        source_path=pdf_path,
        sheet_type=sheet_type,
        template=template,
        text_layer=text_layer,
        page_width=float(page.rect.width),
        page_height=float(page.rect.height),
        is_bom_sheet=is_bom_sheet,
        is_report_page=is_report_page,
    )
    if is_report_page:
        sheet.extraction_notes = ["AutoCheck findings summary - not a drawing"]
        return sheet

    notes: list[str] = []

    if text_layer is TextLayer.NATIVE_TEXT:
        # Trust native extraction — but only if we recognize the template.
        sheet.text_spans = _native_text_spans(page)
        if template is TemplateFamily.UNKNOWN:
            sheet.extraction_confidence = 0.4
            notes.append("unrecognized template")
        else:
            sheet.title_block = tb_mod.extract_titleblock(page, template, filename)
            if is_bom_sheet:
                sheet.bom_rows = bom_mod.extract_bom(page, template)
            sheet.extraction_confidence = 1.0

            # SECOND GATE (defense in depth). Classification must not be the only
            # thing standing between an unreadable sheet and a clean stamp: a
            # hybrid export (real-text title block + geometry body) can classify
            # native_text. If we recognized the template but could not actually
            # read the fields that template is defined by, we did not read the
            # sheet — say so rather than passing it.
            identity = [k for k in ("job_number", "drawing_number")
                        if (c := sheet.title_block.get(k)) and (c.value or "").strip()]
            if not identity:
                sheet.extraction_confidence = 0.4
                notes.append("title block not located on a recognized template "
                             "- verify manually")

            # FAB item numbers are alphanumeric ("A.0100"), so ``row_no`` stays
            # None by design and the MAIN sequence rule cannot apply. What matters
            # is whether the ITEM NO column was actually READ - if it was not, the
            # FAB item rule examines nothing and the sheet has not been checked.
            if template is TemplateFamily.FAB and is_bom_sheet:
                items = [r for r in sheet.bom_rows
                         if (c := r.cells.get("item_no")) and (c.value or "").strip()]
                # A FAB set's last page is often headers + the signature block
                # and no bill of material at all. "Item numbers not read" is not
                # a finding when there is no BOM to read — the page is still
                # checked by the title-block and page-callout rules.
                #
                # Judge that on rows that LOOK like BOM rows (a part number),
                # not on the raw row count: on 8601-021F the signature block
                # yielded six junk rows on a page with no BOM, which was enough
                # to clear a raw-count threshold and push a good page to
                # NEEDS_REVIEW.
                real = [r for r in sheet.bom_rows
                        if (c := r.cells.get("part_no")) and (c.value or "").strip()]
                if len(real) >= _FAB_MIN_BOM_ROWS \
                        and len(items) < 0.5 * len(real):
                    sheet.extraction_confidence = min(sheet.extraction_confidence, 0.5)
                    notes.append(f"fab BOM item numbers not read on most rows "
                                 f"({len(items)}/{len(real)}) - verify manually")
    else:
        # Vector-only or raster: the vector-text trap. OCR and force review.
        sheet.text_spans = ocr_page(page)
        sheet.extraction_confidence = 0.3
        notes.append("OCR - verify manually")

        # HYBRID SHEETS: "the geometry dominates this page" does not mean "the
        # title block is unreadable". AutoCAD routinely exports a TrueType title
        # block as real text while the body goes out as SHX line geometry —
        # which is exactly what the coverage metric is built to catch. But the
        # extractor then threw the native text away and reported "Could not
        # locate the CUST field" about a field plainly reading CAPE ELECTRIC.
        # On 8601-151-A1 that produced five such notes on a legible title block.
        #
        # The CLASSIFICATION is right and stays: the body cannot be verified, so
        # the sheet is NEEDS_REVIEW. Only the conclusion drawn from it was wrong.
        # Read whatever really is readable, and let the engine keep the verdict.
        if template is not TemplateFamily.UNKNOWN and page.get_text().strip():
            try:
                tb = tb_mod.extract_titleblock(page, template, filename)
            except Exception:  # noqa: BLE001 - never let this cost us the OCR path
                tb = {}
            if tb:
                sheet.title_block = tb
                notes.append("title block read from the drawing's own text")
            if is_bom_sheet:
                try:
                    sheet.bom_rows = bom_mod.extract_bom(page, template)
                except Exception:  # noqa: BLE001
                    pass
        if not sheet.text_spans:
            # "The engine is missing" and "the page is blank" are different
            # facts, and reporting the first as the second reads like a
            # statement about the drawing. Either way the sheet is
            # NEEDS_REVIEW — but the note has to say which.
            ok, why = ocr_available()
            notes.append("OCR produced no tokens" if ok
                         else f"OCR engine unavailable ({why}) - this sheet was NOT read")
            sheet.extraction_confidence = 0.1
        if template is TemplateFamily.UNKNOWN:
            notes.append("unrecognized template")

    sheet.extraction_notes = notes
    return sheet


def extract_document(pdf_path: str) -> list[Sheet]:
    """Extract every page of a PDF into a list of ``Sheet``s."""
    sheets: list[Sheet] = []
    doc = fitz.open(pdf_path)
    try:
        for i, page in enumerate(doc):
            sheets.append(extract_sheet(pdf_path, i, page))
    finally:
        doc.close()
    return sheets
