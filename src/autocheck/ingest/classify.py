"""Per-page classification: text layer, template family, sheet type, BOM flag.

Two independent questions:

1. ``classify_text_layer`` — CAN we read this page's text natively, or is it the
   vector-text trap (glyphs drawn as line geometry) / a raster scan that must be
   OCR'd? This gates whether ``document.extract_sheet`` trusts native extraction
   or falls back to OCR + NEEDS_REVIEW.
2. ``classify_sheet`` — which title-block/BOM template (MAIN vs FAB), what sheet
   type (drawing-number suffix), and is it a BOM-bearing sheet?
"""

from __future__ import annotations

import re

from ..models import TemplateFamily, TextLayer

# --------------------------------------------------------------------------- #
# Text-layer classification
# --------------------------------------------------------------------------- #
# A page with real characters normally has hundreds/thousands of them. The
# vector-text trap page (corpus 8601-205-I) has ~70 native chars — only the QC
# stamp — while all the real drawing text is line geometry (1257 drawings).
#
# An ABSOLUTE char threshold is not enough and was demonstrably unsafe: a hybrid
# page (TrueType title block exported as real text + SHX body exported as
# geometry) carries enough native characters to clear any fixed cutoff while its
# real content is still unreadable geometry. AutoCAD produces that hybrid
# routinely. So the primary test is the RATIO of native characters to vector
# objects — how much readable text there is *per unit of drawn content*.
#
# Measured on the corpus (chars per drawing object):
#     8601-205-I  (vector trap) 0.056   <- must be caught
#     8601-011-CG (native, C)   0.478   <- densest legitimate sheet
#     8601-131-A5 (native, A)   2.044
#     8601-141F   (native, fab) 20-33
# 0.20 sits ~8x below the lowest legitimate sheet and ~4x above the trap page.
#
# The ratio alone still leaves a thin margin (a hybrid measured 0.23 against a
# 0.20 cutoff), so the PRIMARY test is spatial COVERAGE: divide the page into a
# grid and compare how many cells contain native text against how many contain
# vector geometry. On a genuinely native sheet the readable text is spread across
# the drawing wherever the geometry is; on a hybrid the native text is confined to
# one band while geometry covers the page.
#
# Measured coverage (text cells / drawing cells, 6x6 grid):
#     8601-205-I  (vector trap)      0.06   <- must be caught
#     hybrid exploit (200+ chars)    0.25   <- must be caught
#     8601-011-CG (native, C)        1.21   <- lowest legitimate sheet
#     8601-131-A5 (native, A)        1.33
#     8601-141F   (native, fab)      3.09
# 0.60 sits ~2x below the lowest legitimate sheet and ~2.4x above the hybrid.
_MIN_NATIVE_CHARS = 5          # below this, no meaningful text layer at all
_VECTOR_TRAP_RATIO = 0.20      # chars-per-drawing below this => text is geometry
_VECTOR_TRAP_DRAWINGS = 400    # only apply the trap tests to geometry-heavy pages
_VECTOR_TRAP_COVERAGE = 0.60   # text-cell / drawing-cell coverage below this => trap
_COVERAGE_GRID = 6             # grid resolution for the coverage test


def _text_coverage(page) -> float:
    """Ratio of grid cells containing native text to cells containing geometry.

    Low values mean the page is covered in drawn content that carries no readable
    text — i.e. the real content is line geometry (the vector-text trap), even if
    a title block or stamp elsewhere contributes plenty of characters.
    """
    n = _COVERAGE_GRID
    w, h = page.rect.width, page.rect.height
    if w <= 0 or h <= 0:
        return 1.0
    text_cells: set = set()
    draw_cells: set = set()
    try:
        for x0, y0, *_rest in page.get_text("words"):
            text_cells.add((int(min(n - 1, (x0 / w) * n)), int(min(n - 1, (y0 / h) * n))))
        for d in page.get_drawings():
            r = d.get("rect")
            if r is None or r.is_empty:
                continue
            draw_cells.add((int(min(n - 1, (r.x0 / w) * n)), int(min(n - 1, (r.y0 / h) * n))))
    except Exception:
        return 1.0
    if not draw_cells:
        return 1.0
    return len(text_cells) / len(draw_cells)


def classify_text_layer(page) -> TextLayer:
    """Classify how readable ``page``'s text is.

    native_text  -> real extractable characters we can trust.
    raster_scan  -> no usable text, but there is a raster image to OCR.
    vector_only  -> no usable text and no image: glyphs are line geometry (or the
                    only native text is the stamp on an otherwise-vector page).

    The vector-text-trap heuristic: a page can carry a tiny bit of native text
    (~70 chars = just the stamp) yet be almost entirely vector geometry. Very low
    native char count AND a high ``get_drawings`` count => vector_only, so it can
    never read as clean off its stamp text.
    """
    native = page.get_text().strip()
    n = len(native)

    if n >= _MIN_NATIVE_CHARS:
        # Looks native — but check for the vector trap before trusting it.
        try:
            n_draw = len(page.get_drawings())
        except Exception:
            n_draw = 0
        if n_draw > _VECTOR_TRAP_DRAWINGS:
            # Geometry-heavy page. Two independent trap tests; either one is
            # enough to refuse to trust the text layer.
            if (n / n_draw) < _VECTOR_TRAP_RATIO:
                return TextLayer.VECTOR_ONLY
            if _text_coverage(page) < _VECTOR_TRAP_COVERAGE:
                # Native text does not cover the drawn content: hybrid export
                # (real-text title block + SHX/geometry body). Not readable.
                return TextLayer.VECTOR_ONLY
        return TextLayer.NATIVE_TEXT

    # No usable native text.
    if page.get_images():
        return TextLayer.RASTER_SCAN
    return TextLayer.VECTOR_ONLY


# --------------------------------------------------------------------------- #
# Sheet-type (drawing-number suffix) parsing
# --------------------------------------------------------------------------- #
# Pattern (Sam): [JOB#]-XXX-Y[Y[Y]] = numeric job prefix, 3-digit run, 1-3 char
# type suffix. The dash before the suffix is optional (e.g. "8601-141F").
_DWGNO_RE = re.compile(r"(\d{3,})-(\d{3})-?([A-Za-z][A-Za-z0-9]{0,2})\b")

# Which suffix families belong to which template, when we can only see the code.
# Used ONLY as a fallback for pages with no text signals at all (the vector
# trap), where the template cannot be read off the page.
#
# Extended from the first full-job run (8601, 61 drawings), which introduced four
# types the 4-drawing corpus never showed: CF, JB3, A1 and bare A. A vector-only
# sheet whose suffix is not listed here classifies as UNKNOWN, which is safe - it
# is NEEDS_REVIEW either way - but it also skips the main-template title-block
# rules, so a genuinely new suffix should be added here as it appears.
# Suffixes seen and understood so far. This is NO LONGER what decides the
# template — an F is a BOM and everything else is a drawing (see
# classify_sheet). It is kept so an unfamiliar sheet type can be SURFACED in the
# run summary: Sam's drawings vary by internal-vs-customer print, sheet size and
# content, so a type nobody has looked at before is worth a mention even though
# it is now classified and checked like every other drawing.
_KNOWN_SUFFIXES = {
    "A", "A1", "A5", "AA", "CF", "CG", "EA", "EA1", "EA2", "EF", "GA",
    "I", "JB1", "JB2", "JB3", "JB4", "JO1", "JO2", "JO3", "JO4",
    "NA1", "NA2", "NC",
}
_FAB_SUFFIXES = {"F"}


def is_familiar_sheet_type(sheet_type: str) -> bool:
    """Has this sheet-type suffix been seen before? Reporting only."""
    return sheet_type in _KNOWN_SUFFIXES or sheet_type in _FAB_SUFFIXES


def parse_sheet_type(text: str) -> str:
    """Return the drawing-number suffix (e.g. 'A5', 'CG', 'I', 'F') or 'UNKNOWN'.

    ``text`` is typically the filename, which is named by drawing number.
    """
    if not text:
        return "UNKNOWN"
    m = _DWGNO_RE.search(text)
    if m:
        return m.group(3).upper()
    return "UNKNOWN"


# --------------------------------------------------------------------------- #
# Template-family classification
# --------------------------------------------------------------------------- #
def _page_text_upper(page) -> str:
    try:
        return page.get_text().upper()
    except Exception:
        return ""


def classify_sheet(page, filename: str) -> tuple[TemplateFamily, str, bool]:
    """Return ``(template_family, sheet_type, is_bom_sheet)``.

    ``sheet_type`` is parsed from the filename's drawing-number suffix.
    ``template_family`` is decided primarily from on-page text signals; when a
    page carries no usable text (the vector trap) the suffix code is used as a
    fallback hint so the right extractor is still dispatched. ``is_bom_sheet`` is
    true when a BOM header is detected, or (fallback) when the family is a
    known BOM-bearing template.
    """
    sheet_type = parse_sheet_type(filename)
    txt = _page_text_upper(page)

    # --- MAIN signals (nVent/Calvert bottom title block) ---
    main_signals = (
        "DWG. OR PART NO." in txt
        or "PROJECT NUMBER" in txt
        or "DISCRETE JOB NUMBERS" in txt
    )
    # --- FAB signals (QR-4.04.16 fabrication form) ---
    fab_signals = (
        "QR-4.04.16" in txt
        or "BILL OF MATERIAL" in txt
        or "DWG/PART" in txt
    )

    if main_signals and not fab_signals:
        family = TemplateFamily.MAIN
    elif fab_signals and not main_signals:
        family = TemplateFamily.FAB
    elif main_signals and fab_signals:
        # Both matched — extremely unlikely; prefer the stronger MAIN marker.
        family = TemplateFamily.MAIN
    else:
        # No text signals (e.g. a vector-only page): fall back to the suffix.
        #
        # **An F suffix is a BOM; everything else is a drawing** (Sam, confirmed
        # 2026-08-07). The drawings vary — internal manufacturing prints vs
        # customer prints, different sheet sizes, different content — but they
        # are all the same title-block family. So the split is F / not-F, not a
        # membership test against a list we have to keep chasing.
        #
        # The list used to be seven suffixes. ONE job produced twenty-four, and
        # seventeen of them were unlisted. Nothing broke, because a page with
        # readable text never reaches this branch — but a sheet that is BOTH an
        # unlisted suffix AND vector-only would have classified UNKNOWN and
        # skipped the main title-block rules. Every vector-only sheet in job
        # 8601 happened to be an I or A1, so we were covered by luck rather
        # than by design.
        if sheet_type in _FAB_SUFFIXES:
            family = TemplateFamily.FAB
        elif sheet_type == "UNKNOWN":
            # No drawing number could be parsed at all — that is genuinely
            # unknown, and must not be silently promoted to a template.
            family = TemplateFamily.UNKNOWN
        else:
            family = TemplateFamily.MAIN

    # --- BOM sheet? ---
    bom_header = (
        "DESCRIPTION" in txt
        and ("DWG. OR PART NO." in txt or "DWG/PART" in txt or "A/S/M" in txt)
    ) or "BILL OF MATERIAL" in txt
    if bom_header:
        is_bom_sheet = True
    else:
        # Fallback: recognized BOM-bearing template even without a readable header
        # (vector page). UNKNOWN template -> not asserted as a BOM sheet.
        is_bom_sheet = family in (TemplateFamily.MAIN, TemplateFamily.FAB)

    return family, sheet_type, is_bom_sheet
