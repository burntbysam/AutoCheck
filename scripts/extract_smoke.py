"""Smoke test for the ingest + extraction layers.

Loops the 4 corpus PDFs and prints, per page: filename, text_layer, template,
sheet_type, is_bom_sheet, extraction_confidence, the key title-block fields, and
the BOM row count + first 3 rows. For the vector-only sheet it reports whether
OCR surfaced a "8600"-like token (the wrong-job contamination).

Run:  python scripts/extract_smoke.py
"""

from __future__ import annotations

import glob
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from autocheck.extract.document import extract_document  # noqa: E402

CORPUS = [
    "corpus/known_good/8601-011-CG REV 2 SHT 1 OF 1.pdf",
    "corpus/known_good/8601-131-A5 REV 2 SHT 1 OF 1.pdf",
    "corpus/known_good/8601-141F REV 1.pdf",
    "corpus/known_bad/8601-205-I REV 1 SHT 1 OF 1.pdf",
]


def _v(cell):
    return cell.value if cell is not None else None


def main() -> None:
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    for rel in CORPUS:
        path = os.path.join(root, rel)
        if not os.path.exists(path):
            print(f"MISSING: {rel}")
            continue
        fname = os.path.basename(path)
        print("=" * 78)
        print(fname)
        sheets = extract_document(path)
        for s in sheets:
            tb = s.title_block
            print(
                f"  p{s.page_no}: layer={s.text_layer.value:12s} "
                f"tmpl={s.template.value:7s} type={s.sheet_type:6s} "
                f"bom_sheet={str(s.is_bom_sheet):5s} conf={s.extraction_confidence:.2f}"
            )
            if s.extraction_notes:
                print(f"       notes: {s.extraction_notes}")
            print(
                f"       TB job={_v(tb.get('job_number'))!r} "
                f"cust={_v(tb.get('customer'))!r} "
                f"dwg={_v(tb.get('drawing_number'))!r} "
                f"po={_v(tb.get('customer_po'))!r} "
                f"rev={_v(tb.get('revision'))!r} scale={_v(tb.get('scale'))!r}"
            )
            print(f"       #bom_rows={len(s.bom_rows)}")
            for r in s.bom_rows[:3]:
                c = r.cells
                print(
                    f"         row_no={r.row_no} item={_v(c.get('item'))!r} "
                    f"part_no={_v(c.get('part_no'))!r} "
                    f"desc={_v(c.get('description'))!r}"
                )
            # Vector-only OCR: did "8600"/"8601" surface?
            if s.text_layer.value != "native_text":
                hits = [
                    (sp.text, round(sp.confidence, 2))
                    for sp in s.text_spans
                    if any(k in sp.text for k in ("860", "8600", "8601", "205"))
                ]
                print(f"       OCR job-ish tokens: {hits}")
                print(f"       OCR total spans: {len(s.text_spans)}")


if __name__ == "__main__":
    main()
