"""OCR fallback for the vector-text trap.

Vector-only and raster pages have no trustworthy native text. We rasterize at 4x
(~288 dpi), run tesseract's ``image_to_data`` for word-level boxes + per-word
confidence, and convert the pixel boxes back to PDF points by dividing by the
render scale. Every span is tagged ``source="ocr"`` with a fractional confidence
so downstream layers can never mistake it for clean native text.

**Two page-segmentation modes, unioned.** This is not belt-and-braces, it is
required. Measured on the real corpus:

  * psm 3 (default, "fully automatic") assumes a page of prose. On ``8601-205-I``
    it found 1 of the 3 wrong-job "8600" tokens - the tool reported the one
    drawing with known errors as having none.
  * psm 11 ("sparse text, find as much as possible, no particular order")
    describes an engineering drawing exactly: scattered labels, no paragraphs.
    It finds all 3.
  * But psm 11 drops things psm 3 keeps, including the customer P.O.
    ``$203726167`` and most dimension callouts.

Neither is a superset, so we run both and merge. On a sheet that is already
NEEDS_REVIEW by definition, recall is worth more than the extra ~2s.
"""

from __future__ import annotations

import fitz

try:
    import pytesseract
    from pytesseract import Output
    from PIL import Image

    _OCR_AVAILABLE = True
except Exception:  # pragma: no cover - environment guard
    _OCR_AVAILABLE = False

from ..models import BBox, TextSpan

# Sparse-text first: on a drawing it is the better reader, so when the two modes
# disagree about the same spot its version wins.
PSM_MODES = (11, 3)

# OCR routinely reads a hyphen as an en/em dash or a minus sign. A drawing number
# is "8600-205-I"; leaving the dash unnormalized means the drawing-number pattern
# never matches and the contamination goes unreported.
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")


def normalize_ocr_text(s: str) -> str:
    """Fold OCR's dash variants down to a plain hyphen."""
    return s.translate(_DASHES)


def ocr_available() -> tuple[bool, str]:
    """Is a working tesseract actually reachable? Returns (ok, reason).

    ``pytesseract`` is only a wrapper around a separate binary, and every failure
    to reach that binary previously arrived as an empty span list — identical to
    "OCR ran and this page is blank". That silence is dangerous in both
    directions:

      * in the product, "engine missing" was reported to the user as "OCR
        produced no tokens", which reads like a fact about the drawing;
      * in the test suite it is worse. Windows CI ran the whole suite with NO
        tesseract on PATH for 16 builds. Every OCR-dependent assertion was
        vacuous, and the vector-text trap — the defense this tool exists for —
        was never actually exercised on the platform we ship.

    So the question "can we OCR at all?" is asked explicitly and answered
    separately from "what did OCR find?".
    """
    if not _OCR_AVAILABLE:
        return False, "pytesseract/Pillow not installed"
    try:
        return True, f"tesseract {pytesseract.get_tesseract_version()}"
    except Exception as exc:  # noqa: BLE001 - any failure to reach the binary
        return False, f"tesseract binary not reachable: {exc}"


def _overlaps(a: BBox, b: BBox) -> bool:
    """Do two boxes cover substantially the same spot on the page?

    Used to merge the two segmentation passes. Without this the same token is
    reported twice at coordinates one point apart, and a single wrong job number
    would count as two errors.
    """
    ix = min(a.x1, b.x1) - max(a.x0, b.x0)
    iy = min(a.y1, b.y1) - max(a.y0, b.y0)
    if ix <= 0 or iy <= 0:
        return False
    inter = ix * iy
    smaller = min((a.x1 - a.x0) * (a.y1 - a.y0), (b.x1 - b.x0) * (b.y1 - b.y0))
    return smaller > 0 and inter / smaller >= 0.5


def _run(page, scale: int, psm: int) -> list[TextSpan]:
    # annots=False is deliberate: OCR must read the DRAWING, not our own markup.
    # get_pixmap renders annotations by default, so re-checking a marked-up copy
    # fed AutoCheck's red boxes back into tesseract — and those boxes sit exactly
    # on top of the text they flag. On 8601-202-I that hid the wrong job number
    # underneath its own highlight: Linux tesseract still read it, Windows
    # tesseract did not, so the corpus passed here and failed in CI.
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), annots=False)
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    try:
        data = pytesseract.image_to_data(
            img, output_type=Output.DICT, config=f"--psm {psm}"
        )
    except Exception:  # pragma: no cover - tesseract binary missing/broken
        return []

    spans: list[TextSpan] = []
    for i in range(len(data["text"])):
        text = normalize_ocr_text((data["text"][i] or "").strip())
        if not text:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if conf < 0:
            continue

        x = float(data["left"][i]) / scale
        y = float(data["top"][i]) / scale
        w = float(data["width"][i]) / scale
        h = float(data["height"][i]) / scale

        spans.append(
            TextSpan(
                text=text,
                bbox=BBox(x0=x, y0=y, x1=x + w, y1=y + h),
                source="ocr",
                confidence=max(0.0, min(1.0, conf / 100.0)),
            )
        )
    return spans


def ocr_page(page, scale: int = 4, modes: tuple[int, ...] = PSM_MODES) -> list[TextSpan]:
    """OCR ``page`` in every mode in ``modes`` and return merged ``TextSpan``s.

    ``scale`` is the PyMuPDF render matrix factor (4 ~= 288 dpi). Pixel boxes are
    divided by ``scale`` to return to PDF coordinate space. Confidence is
    tesseract's per-word conf / 100.

    Spans covering the same spot are merged rather than repeated, so a token both
    passes read yields one span, not two near-identical ones.
    """
    if not _OCR_AVAILABLE:
        return []

    merged: list[TextSpan] = []
    for psm in modes:
        for span in _run(page, scale, psm):
            dup = next((m for m in merged
                        if m.text == span.text and _overlaps(m.bbox, span.bbox)), None)
            if dup is None:
                # A different reading of the same spot (e.g. "8600-205-=|" vs
                # "8600-205-|"). The earlier mode is the better reader for
                # drawings, so keep it and drop this one.
                near = next((m for m in merged if _overlaps(m.bbox, span.bbox)), None)
                if near is not None:
                    continue
                merged.append(span)
            elif span.confidence > dup.confidence:
                merged[merged.index(dup)] = span
    return merged
