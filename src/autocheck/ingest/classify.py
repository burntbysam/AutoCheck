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
# stamp — while all the real drawing text is line geometry (1257 drawings). So a
# low native char count *combined with* a high drawing count means the text we
# can read is not the real content; treat it as vector_only and force OCR.
_MIN_NATIVE_CHARS = 5          # below this, no meaningful text layer at all
_VECTOR_TRAP_CHARS = 200       # "very low" native char count
_VECTOR_TRAP_DRAWINGS = 400    # "high" vector-geometry count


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
        if n < _VECTOR_TRAP_CHARS and n_draw > _VECTOR_TRAP_DRAWINGS:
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
_MAIN_SUFFIXES = {"A5", "CG", "I"}
_FAB_SUFFIXES = {"F"}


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
        # No text signals (e.g. vector-only page): fall back to the suffix code.
        if sheet_type in _MAIN_SUFFIXES:
            family = TemplateFamily.MAIN
        elif sheet_type in _FAB_SUFFIXES:
            family = TemplateFamily.FAB
        else:
            family = TemplateFamily.UNKNOWN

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
