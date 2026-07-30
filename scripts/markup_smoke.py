"""Smoke test for the report/markup layer.

Synthesizes a small DocumentReport with fake findings on a known-good sheet,
runs write_annotated_pdf for a FLAGGED case and a CLEAN case, renders page 1 of
each output to PNG, and reports:
  * did the stamp land in empty space (post-stamp verify residual == 0)?
  * are the red finding boxes on the intended bbox?
  * was the source PDF left byte-for-byte intact?

Run:  python scripts/markup_smoke.py
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import fitz
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from autocheck.models import (  # noqa: E402
    BBox, CheckOutcome, DocumentReport, Finding, IssueCategory, PageReport,
    Region, RuleClass, Severity, Status, TemplateFamily, TextLayer,
)
from autocheck.report.writer import write_annotated_pdf  # noqa: E402

SRC = ROOT / "corpus" / "known_good" / "8601-131-A5 REV 2 SHT 1 OF 1.pdf"
OUT = ROOT / "out"
INITIALS = "SS"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _find_a_bbox() -> BBox:
    """Pick a real text bbox on the source so the red box lands on something."""
    doc = fitz.open(SRC)
    pg = doc[0]
    d = pg.get_text("dict")
    for b in d["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                t = s["text"].strip()
                # a distinctive BOM/title-block token, comfortably inside the page
                if len(t) >= 4 and s["bbox"][1] > 200:
                    bb = s["bbox"]
                    doc.close()
                    return BBox(x0=bb[0], y0=bb[1], x1=bb[2], y1=bb[3])
    doc.close()
    # fallback
    return BBox(x0=300, y0=400, x1=380, y1=414)


def _flagged_report(bbox: BBox) -> DocumentReport:
    fail = Finding(
        rule_id="contamination_job_number",
        title="Wrong job number in title block",
        severity=Severity.ERROR,
        rule_class=RuleClass.INTRINSIC,
        category=IssueCategory.BOM,
        status=Status.FAIL,
        page_no=0,
        region=Region.TITLE_BLOCK,
        sheet_type="A5",
        bbox=bbox,
        message="Job number reads 8600 but this drawing belongs to job 8601.",
        expected="8601",
        found="8600",
    )
    review_no_bbox = Finding(
        rule_id="ocr_manual_verify",
        title="OCR extraction - verify manually",
        severity=Severity.WARNING,
        rule_class=RuleClass.INTRINSIC,
        category=IssueCategory.BOM,
        status=Status.NEEDS_REVIEW,
        page_no=0,
        region=Region.UNKNOWN,
        sheet_type="A5",
        bbox=None,
        message="This sheet relied on OCR; confirm the extracted values by hand.",
    )
    page = PageReport(
        page_no=0, sheet_type="A5", template=TemplateFamily.MAIN,
        text_layer=TextLayer.NATIVE_TEXT,
        outcomes=[
            CheckOutcome(rule_id="contamination_job_number", page_no=0,
                         status=Status.FAIL, finding=fail),
            CheckOutcome(rule_id="ocr_manual_verify", page_no=0,
                         status=Status.NEEDS_REVIEW, finding=review_no_bbox),
        ],
    )
    return DocumentReport(source_path=str(SRC), page_reports=[page])


def _clean_report() -> DocumentReport:
    page = PageReport(
        page_no=0, sheet_type="A5", template=TemplateFamily.MAIN,
        text_layer=TextLayer.NATIVE_TEXT,
        outcomes=[
            CheckOutcome(rule_id="contamination_job_number", page_no=0,
                         status=Status.PASS),
            CheckOutcome(rule_id="bom_sequence", page_no=0, status=Status.PASS),
        ],
    )
    return DocumentReport(source_path=str(SRC), page_reports=[page])


def _render_png(pdf: Path, out_png: Path) -> None:
    doc = fitz.open(pdf)
    pix = doc[0].get_pixmap(matrix=fitz.Matrix(2, 2))
    pix.save(str(out_png))
    doc.close()


def _dark_in_footprint(pdf: Path, foot) -> int:
    """Count dark px under a footprint rect on page 1 (excluding our own stamp)."""
    # Re-render the whole page at the stamp region for a collision read.
    doc = fitz.open(pdf)
    rect = fitz.Rect(*foot)
    pix = doc[0].get_pixmap(matrix=fitz.Matrix(3, 3), clip=rect,
                            colorspace=fitz.csGRAY, alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    doc.close()
    return int((arr < 200).sum())


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"source: {SRC}")
    print(f"source exists: {SRC.exists()}")
    src_sha_before = _sha(SRC)
    src_size_before = SRC.stat().st_size

    bbox = _find_a_bbox()
    print(f"\nchosen finding bbox (a real text span): "
          f"({bbox.x0:.1f},{bbox.y0:.1f},{bbox.x1:.1f},{bbox.y1:.1f})")

    # --- FLAGGED ---
    flagged = _flagged_report(bbox)
    print(f"\n[FLAGGED]  is_clean={flagged.is_clean}  b_count={flagged.b_count}  "
          f"status={flagged.document_status.value}")
    out_flag = write_annotated_pdf(SRC, flagged, OUT, INITIALS, flatten=False)
    pl_flag = write_annotated_pdf.last_placement
    print(f"  output: {out_flag}")
    print(f"  filename: {out_flag.name}")
    print(f"  stamp footprint (x0,y0,x1,y1): "
          f"({pl_flag.footprint[0]:.1f},{pl_flag.footprint[1]:.1f},"
          f"{pl_flag.footprint[2]:.1f},{pl_flag.footprint[3]:.1f})")
    print(f"  stamp box1: {tuple(round(v,1) for v in pl_flag.box1)}")
    print(f"  stamp box2: {tuple(round(v,1) for v in pl_flag.box2)}")
    print(f"  threshold_level={pl_flag.threshold_level} "
          f"window_dark={pl_flag.window_dark} "
          f"verify_residual={pl_flag.verify_residual} "
          f"fallback={pl_flag.fallback}")
    if pl_flag.notes:
        print(f"  notes: {pl_flag.notes}")

    # --- CLEAN ---
    clean = _clean_report()
    print(f"\n[CLEAN]  is_clean={clean.is_clean}  b_count={clean.b_count}  "
          f"status={clean.document_status.value}")
    out_clean = write_annotated_pdf(SRC, clean, OUT, INITIALS, flatten=False)
    pl_clean = write_annotated_pdf.last_placement
    print(f"  output: {out_clean}")
    print(f"  filename: {out_clean.name}")
    print(f"  stamp footprint (x0,y0,x1,y1): "
          f"({pl_clean.footprint[0]:.1f},{pl_clean.footprint[1]:.1f},"
          f"{pl_clean.footprint[2]:.1f},{pl_clean.footprint[3]:.1f})")
    print(f"  threshold_level={pl_clean.threshold_level} "
          f"window_dark={pl_clean.window_dark} "
          f"verify_residual={pl_clean.verify_residual} "
          f"fallback={pl_clean.fallback}")

    # --- PNGs ---
    png_flag = OUT / "smoke_flagged_p1.png"
    png_clean = OUT / "smoke_clean_p1.png"
    _render_png(out_flag, png_flag)
    _render_png(out_clean, png_clean)
    print(f"\nPNG (flagged): {png_flag}")
    print(f"PNG (clean):   {png_clean}")

    # --- Collision read: original content under the footprint (pre-stamp) ---
    orig_dark_flag = _dark_in_footprint(SRC, pl_flag.footprint)
    orig_dark_clean = _dark_in_footprint(SRC, pl_clean.footprint)
    print(f"\ncollision check (dark px of ORIGINAL page content under footprint):")
    print(f"  flagged footprint: {orig_dark_flag}  -> "
          f"{'CLEAR' if orig_dark_flag == 0 else 'COLLISION'}")
    print(f"  clean footprint:   {orig_dark_clean}  -> "
          f"{'CLEAR' if orig_dark_clean == 0 else 'COLLISION'}")

    # --- Red box on the intended bbox? Verify a red annotation exists there. ---
    doc = fitz.open(out_flag)
    pg = doc[0]
    padded = bbox.padded(2.0, 1.0)
    want = fitz.Rect(padded.x0, padded.y0, padded.x1, padded.y1)
    found_box = False
    for a in pg.annots() or []:
        if a.type[0] == fitz.PDF_ANNOT_SQUARE:
            r = a.rect
            if abs(r.x0 - want.x0) < 1.5 and abs(r.y0 - want.y0) < 1.5 and \
               abs(r.x1 - want.x1) < 1.5 and abs(r.y1 - want.y1) < 1.5:
                found_box = True
    n_annots = len(list(pg.annots() or []))
    doc.close()
    print(f"\nred rect annotation on intended bbox (padded 2x/1y): {found_box}")
    print(f"live annotations on flagged page 1: {n_annots}")

    # --- Source integrity ---
    src_sha_after = _sha(SRC)
    src_size_after = SRC.stat().st_size
    intact = (src_sha_before == src_sha_after and src_size_before == src_size_after)
    print(f"\nsource intact (sha256 + size unchanged): {intact}")
    if not intact:
        print("  !!! SOURCE MODIFIED - this is a hard failure !!!")

    print("\n--- SMOKE VERDICT ---")
    ok = (
        pl_flag.verify_residual == 0 and pl_clean.verify_residual == 0
        and orig_dark_flag == 0 and orig_dark_clean == 0
        and found_box and intact
    )
    print("PASS" if ok else "CHECK OUTPUT ABOVE")


if __name__ == "__main__":
    main()
