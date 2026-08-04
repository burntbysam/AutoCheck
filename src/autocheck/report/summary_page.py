"""Appended comment-summary page listing every finding on the document."""

from __future__ import annotations

import fitz  # PyMuPDF

from ..models import DocumentReport, Status

# Printed at the top of every summary page and matched by ingest.classify so
# AutoCheck can recognise its own report. Without it, re-checking a results
# folder makes AutoCheck read the summary page as a drawing and flag the job
# numbers QUOTED IN ITS OWN FINDINGS — on 8601-202-I that turned one real error
# into three, two of them phantoms of the first.
SUMMARY_MARKER = "AutoCheck - Findings Summary"

RED = (1.0, 0.0, 0.0)
BLACK = (0.0, 0.0, 0.0)
GREY = (0.35, 0.35, 0.35)

_MARGIN = 40.0
_LINE = 12.0


def _wrap(text: str, width: int) -> list[str]:
    words = text.split()
    lines, cur = [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}".strip()
    if cur:
        lines.append(cur)
    return lines or [""]


def append_summary_page(doc: "fitz.Document",
                        document_report: DocumentReport) -> "fitz.Page":
    """Append a new LAST page summarising every finding. Returns the page."""
    # Match the first page size where possible; fall back to US Letter landscape.
    if doc.page_count:
        r = doc[0].rect
        width, height = r.width, r.height
    else:
        width, height = 792.0, 612.0
    page = doc.new_page(width=width, height=height)

    findings = document_report.all_findings
    n_fail = sum(1 for f in findings if f.status is Status.FAIL)
    n_review = sum(1 for f in findings if f.status is Status.NEEDS_REVIEW)
    b = document_report.b_count

    y = _MARGIN
    page.insert_text((_MARGIN, y), SUMMARY_MARKER,
                     fontname="helv", fontsize=16, color=BLACK)
    y += 20
    status = document_report.document_status.value
    hdr = (f"Document status: {status}     "
           f"FAIL: {n_fail}     NEEDS_REVIEW: {n_review}     B (unique): {b}")
    hdr_color = BLACK if document_report.is_clean else RED
    page.insert_text((_MARGIN, y), hdr, fontname="helv", fontsize=10,
                     color=hdr_color)
    y += 10
    page.draw_line((_MARGIN, y), (width - _MARGIN, y), color=GREY, width=0.75)
    y += 16

    # Checks that self-disabled for missing reference data. These are NOT failures,
    # but the sheet was not fully verified and the page must say so — otherwise a
    # partial check reads as a complete one.
    skipped = {}
    for pr in document_report.page_reports:
        for o in pr.outcomes:
            if o.skipped_reason and o.finding is None:
                skipped[o.rule_id] = o.skipped_reason

    if skipped:
        page.insert_text((_MARGIN, y),
                         f"Checks NOT performed ({len(skipped)}) - this sheet was "
                         f"not fully verified:",
                         fontname="helv", fontsize=10, color=RED)
        y += _LINE + 2
        for rid, why in sorted(skipped.items()):
            page.insert_text((_MARGIN + 12, y), f"- {rid}: {why}",
                             fontname="helv", fontsize=8, color=BLACK)
            y += _LINE
        y += 8

    if not findings:
        msg = ("No findings - every check that ran passed."
               if skipped else
               "No findings - every applicable check passed.")
        page.insert_text((_MARGIN, y), msg, fontname="helv", fontsize=10, color=BLACK)
        return page

    # Column header row.
    col_pg = _MARGIN
    col_region = _MARGIN + 40
    col_rule = _MARGIN + 150
    col_status = _MARGIN + 330
    col_note = _MARGIN + 430
    note_width = max(20, int((width - _MARGIN - col_note) / 5.2))

    def _header():
        nonlocal y
        page.insert_text((col_pg, y), "Pg", fontname="hebo", fontsize=8, color=GREY)
        page.insert_text((col_region, y), "Region", fontname="hebo", fontsize=8, color=GREY)
        page.insert_text((col_rule, y), "Rule", fontname="hebo", fontsize=8, color=GREY)
        page.insert_text((col_status, y), "Status", fontname="hebo", fontsize=8, color=GREY)
        page.insert_text((col_note, y), "Note", fontname="hebo", fontsize=8, color=GREY)
        y += _LINE

    _header()

    for f in findings:
        note = f.message or ""
        if f.expected is not None:
            note += f"  (expected: {f.expected}"
            note += f"; found: {f.found})" if f.found is not None else ")"
        elif f.found is not None:
            note += f"  (found: {f.found})"
        note_lines = _wrap(note, note_width)
        rule_lines = _wrap(f"{f.rule_id}: {f.title}", 34)
        rowspan = max(len(note_lines), len(rule_lines))

        # Page break if needed.
        if y + rowspan * _LINE > height - _MARGIN:
            page = doc.new_page(width=width, height=height)
            y = _MARGIN
            _header()

        row_color = RED if f.status in (Status.FAIL, Status.NEEDS_REVIEW) else BLACK
        page.insert_text((col_pg, y), str(f.page_no + 1),
                         fontname="helv", fontsize=8, color=BLACK)
        page.insert_text((col_region, y), f.region.value,
                         fontname="helv", fontsize=8, color=BLACK)
        for i, rl in enumerate(rule_lines):
            page.insert_text((col_rule, y + i * _LINE), rl,
                             fontname="helv", fontsize=8, color=BLACK)
        page.insert_text((col_status, y), f.status.value,
                         fontname="helv", fontsize=8, color=row_color)
        for i, nl in enumerate(note_lines):
            page.insert_text((col_note, y + i * _LINE), nl,
                             fontname="helv", fontsize=8, color=BLACK)
        # Separator sits just below THIS row's last baseline. (It used to be drawn
        # at y-3 after y had already advanced, which struck it through the next
        # row's text.)
        sep_y = y + (rowspan - 1) * _LINE + 3
        page.draw_line((_MARGIN, sep_y), (width - _MARGIN, sep_y),
                       color=(0.85, 0.85, 0.85), width=0.4)
        y += rowspan * _LINE + 4

    return page
