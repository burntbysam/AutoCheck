"""Finding annotations: red rectangle + attached PDF comment, in plain language.

Live mode (default) uses REAL annotation objects so a designer can open the PDF
and reply / mark resolved:
  * ``page.add_rect_annot`` — a tight red box around ``finding.bbox``.
  * ``page.add_text_annot`` — a sticky-note comment carrying the shop-language
    explanation (rule / what's wrong / expected / found).

``flatten=True`` produces an archival copy: the box is drawn as vector geometry
(``page.draw_rect``) and the note is baked in as visible text (``insert_textbox``)
instead of a live annotation.

NEEDS_REVIEW findings are made as loud as FAIL: they always get a comment, and a
NEEDS_REVIEW finding with no bbox becomes a page-level note so the sheet can
never quietly read as checked.
"""

from __future__ import annotations

import fitz  # PyMuPDF

from ..models import Finding, Status

RED = (1.0, 0.0, 0.0)
BOX_STROKE = 1.5
PAD_X = 2.0
PAD_Y = 1.0

# Page-level note anchor for bbox-less findings (top-left, inside the margin).
_PAGE_NOTE_ANCHOR = (24.0, 24.0)

# A sticky-note icon is about 20pt square and OPAQUE. Anchoring it at the box's
# top-left corner (the obvious choice) parks it squarely on top of the very text
# the box is drawing attention to: on 8601-205-I it hid the "8" of 8600, the
# whole PROJECT NUMBER value, and the "CAL" of the tag. Put it beside the box.
_ICON = 20.0
_ICON_GAP = 3.0


def _note_origin_beside(page: "fitz.Page", rect: "fitz.Rect") -> tuple[float, float]:
    """Top-left origin for a note icon placed clear of ``rect``.

    Preference order: left of the box, right of it, above it, below it. The
    designer must be able to read the flagged text with the note in place.
    """
    w, h = page.rect.width, page.rect.height
    margin = 2.0

    left = rect.x0 - _ICON - _ICON_GAP
    if left >= margin:
        return (left, max(margin, min(rect.y0, h - _ICON - margin)))

    right = rect.x1 + _ICON_GAP
    if right + _ICON <= w - margin:
        return (right, max(margin, min(rect.y0, h - _ICON - margin)))

    above = rect.y0 - _ICON - _ICON_GAP
    if above >= margin:
        return (max(margin, min(rect.x0, w - _ICON - margin)), above)

    below = min(rect.y1 + _ICON_GAP, h - _ICON - margin)
    return (max(margin, min(rect.x0, w - _ICON - margin)), max(margin, below))


def _body_text(finding: Finding) -> str:
    """Plain shop-language note body built from the finding."""
    status = "NEEDS REVIEW" if finding.status is Status.NEEDS_REVIEW else "FAIL"
    lines = [f"[{status}] {finding.title}"]
    if finding.message:
        lines.append(finding.message.strip())
    if finding.expected is not None:
        lines.append(f"Expected: {finding.expected}")
    if finding.found is not None:
        lines.append(f"Found: {finding.found}")
    lines.append(f"Rule: {finding.rule_id}  |  Region: {finding.region.value}")
    return "\n".join(lines)


def _rect_for(finding: Finding) -> "fitz.Rect | None":
    if finding.bbox is None:
        return None
    b = finding.bbox.padded(PAD_X, PAD_Y)
    return fitz.Rect(b.x0, b.y0, b.x1, b.y1)


def annotate_finding(page: "fitz.Page", finding: Finding,
                     flatten: bool = False) -> None:
    """Annotate one finding on ``page``.

    Draws a tight red box around the (padded) bbox and attaches a comment. A
    NEEDS_REVIEW finding with no bbox is rendered as a loud page-level note.
    """
    rect = _rect_for(finding)
    body = _body_text(finding)
    is_review = finding.status is Status.NEEDS_REVIEW

    if rect is None:
        _page_level_note(page, body, flatten, loud=is_review)
        return

    if flatten:
        # Archival: bake the box + note as static content.
        page.draw_rect(rect, color=RED, width=BOX_STROKE, fill=None)
        note_rect = fitz.Rect(rect.x0, rect.y1 + 2, rect.x0 + 220, rect.y1 + 66)
        page.insert_textbox(note_rect, body, fontname="helv", fontsize=7,
                            color=RED, align=0)
        return

    # Live annotations.
    rect_annot = page.add_rect_annot(rect)
    rect_annot.set_colors(stroke=RED)
    rect_annot.set_border(width=BOX_STROKE)
    rect_annot.set_info(title="AutoCheck", content=finding.title)
    rect_annot.update()

    # Sticky-note comment BESIDE the box, never on top of it. A different icon
    # for NEEDS_REVIEW keeps it visually distinct from a hard FAIL.
    icon = "Note" if is_review else "Comment"
    text_annot = page.add_text_annot(_note_origin_beside(page, rect), body, icon=icon)
    text_annot.set_colors(stroke=RED)
    text_annot.set_info(title="AutoCheck", content=body)
    text_annot.update()


# Vertical step between stacked page-level notes, so multiple bbox-less findings
# do not pile up on one another and render as a single icon (hiding the rest).
_PAGE_NOTE_STEP = 22.0


def _next_page_note_origin(page: "fitz.Page") -> tuple[float, float]:
    """Stagger successive page-level notes down the left margin."""
    n = getattr(page, "_autocheck_page_notes", 0)
    setattr(page, "_autocheck_page_notes", n + 1)
    x, y = _PAGE_NOTE_ANCHOR
    y += n * _PAGE_NOTE_STEP
    # Wrap into a second column rather than running off the page.
    if y > page.rect.height - 40:
        x += 26.0
        y = _PAGE_NOTE_ANCHOR[1] + ((y - _PAGE_NOTE_ANCHOR[1]) % (page.rect.height - 80))
    return (x, y)


def _page_level_note(page: "fitz.Page", body: str, flatten: bool,
                     loud: bool) -> None:
    """A note not tied to a bbox — used for NEEDS_REVIEW sheets with no location."""
    banner = "SHEET NEEDS REVIEW - NOT VERIFIED CLEAN\n" + body if loud else body
    origin = _next_page_note_origin(page)
    if flatten:
        note_rect = fitz.Rect(origin[0], origin[1], origin[0] + 300, origin[1] + 90)
        page.draw_rect(note_rect, color=RED, width=1.0, fill=None)
        page.insert_textbox(note_rect, banner, fontname="helv", fontsize=8,
                            color=RED, align=0)
        return
    annot = page.add_text_annot(origin, banner, icon="Note")
    annot.set_colors(stroke=RED)
    annot.set_info(title="AutoCheck", content=banner)
    annot.update()
