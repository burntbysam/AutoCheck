"""Engine + conditions regression tests (synthetic sheets, no PDFs needed)."""

from autocheck.models import (
    BBox, Cell, BomRow, Sheet, TextSpan, JobContext, Status, TemplateFamily, TextLayer,
)
from autocheck.rules.loader import load_rules
from autocheck.rules.engine import evaluate_document
from autocheck.reference.context import load_job_context


RULES = load_rules()


def _cell(v, x=10.0, y=10.0):
    return Cell(value=v, bbox=BBox(x0=x, y0=y, x1=x + 50, y1=y + 10))


def _ctx():
    return JobContext(job_number="8601", customer="CAPE ELECTRIC",
                      drawing_number_pattern=r"^8601-\d{3}-?[A-Z0-9]{1,3}$")


def _clean_sheet():
    return Sheet(
        page_no=0, source_path="c.pdf", sheet_type="A5", template=TemplateFamily.MAIN,
        text_layer=TextLayer.NATIVE_TEXT, is_bom_sheet=True, extraction_confidence=1.0,
        title_block={"job_number": _cell("8601"), "customer": _cell("CAPE ELECTRIC"),
                     "drawing_number": _cell("8601-131-A5"), "scale": _cell("NTS")},
        bom_rows=[BomRow(row_no=i, cells={"item": _cell(str(i)), "description": _cell(f"P{i}"),
                  "part_no": _cell("x")}, bbox=BBox(x0=0, y0=i * 10, x1=9, y1=i * 10 + 8))
                  for i in (1, 2, 3)],
    )


def test_clean_sheet_is_clean():
    r = evaluate_document([_clean_sheet()], _ctx(), RULES)
    assert r.is_clean
    assert r.document_status is Status.PASS
    assert r.b_count == 0


def test_extrinsic_rules_are_skipped_not_tainting():
    r = evaluate_document([_clean_sheet()], _ctx(), RULES)
    skipped = [o for p in r.page_reports for o in p.outcomes
               if o.skipped_reason and o.finding is None]
    ids = {o.rule_id for o in skipped}
    assert {"EX-JOB-MATCH", "EX-BOM-MATCH", "EX-RATINGS"} <= ids
    # ...and they did not prevent the clean stamp
    assert r.is_clean


def test_contamination_flags_foreign_identity_fields():
    # v1.0 contamination is an IDENTITY-FIELD check: the drawing's own job/project
    # number and drawing number must carry this job's number.
    s = Sheet(
        page_no=0, source_path="b.pdf", sheet_type="I", template=TemplateFamily.MAIN,
        text_layer=TextLayer.NATIVE_TEXT, extraction_confidence=1.0,
        # Customer matches the ctx on purpose: since TB-CUSTOMER-MATCHES exists
        # (the canary-run rules, 2026-08-19) a wrong customer is a FOURTH real
        # error, and this test measures only contamination + the pattern rule.
        title_block={"job_number": _cell("8600", x=10, y=10),
                     "customer": _cell("CAPE ELECTRIC", x=10, y=30),
                     "drawing_number": _cell("8600-205-I", x=10, y=50),
                     "scale": _cell("NTS", x=10, y=70)},
    )
    r = evaluate_document([s], _ctx(), RULES)
    assert r.document_status is Status.FAIL
    cj = [f for f in r.all_findings if f.rule_id == "CONTAM-JOB"]
    assert len(cj) == 2                      # job_number + drawing_number
    assert all(f.found == "8600" for f in cj)
    # A wrong-job drawing number also fails the drawing-number pattern rule; both
    # are real, separately-actionable errors.
    assert r.b_count == 3


def test_legitimate_cross_job_part_numbers_not_flagged():
    # REGRESSION: 141F (known-good) carries legitimate BOM part numbers
    # 8576-302-I / 8576-307-I and catalog numbers like 1100182. A body scan used to
    # flag these; the identity-field check must leave them alone.
    s = _clean_sheet()
    s.bom_rows = [
        BomRow(row_no=1, cells={"item": _cell("1"), "part_no": _cell("8576-302-I"),
               "description": _cell("CAP,TERMINAL,CERAMIC,1100182")},
               bbox=BBox(x0=0, y0=10, x1=99, y1=18)),
        BomRow(row_no=2, cells={"item": _cell("2"), "part_no": _cell("8576-307-I"),
               "description": _cell("BRACKET")}, bbox=BBox(x0=0, y0=20, x1=99, y1=28)),
    ]
    s.text_spans = [TextSpan(text="8576-302-I", bbox=BBox(x0=5, y0=10, x1=60, y1=18)),
                    TextSpan(text="CAP,TERMINAL,CERAMIC,1100182", bbox=BBox(x0=5, y0=20, x1=99, y1=28))]
    r = evaluate_document([s], _ctx(), RULES)
    assert not [f for f in r.all_findings if f.rule_id == "CONTAM-JOB"]
    assert r.is_clean


def test_note_rows_do_not_break_item_sequence():
    # REGRESSION: 011-CG has blank pre-numbered template rows (20..48) and note text
    # ("QUANTITIES SHOWN FOR (1) ASSEMBLY") landing in the description column. Only
    # rows with a part number are real items.
    s = _clean_sheet()
    s.bom_rows = [
        BomRow(row_no=1, cells={"item": _cell("1"), "part_no": _cell("A"),
               "description": _cell("REAL")}, bbox=BBox(x0=0, y0=10, x1=99, y1=18)),
        BomRow(row_no=2, cells={"item": _cell("2"), "part_no": _cell("B"),
               "description": _cell("REAL")}, bbox=BBox(x0=0, y0=20, x1=99, y1=28)),
        BomRow(row_no=29, cells={"item": _cell("29"),
               "description": _cell("QUANTITIES SHOWN FOR (1) ASSEMBLY")},
               bbox=BBox(x0=0, y0=30, x1=99, y1=38)),
        BomRow(row_no=35, cells={"item": _cell("35")}, bbox=BBox(x0=0, y0=40, x1=99, y1=48)),
    ]
    r = evaluate_document([s], _ctx(), RULES)
    assert not [f for f in r.all_findings if f.rule_id == "IC-BOM-ITEM-SEQ"]


def test_same_token_not_double_counted_across_detectors():
    # Foreign job in the drawing_number field: direct check + token scan see the
    # same bbox -> counts once.
    s = Sheet(
        page_no=0, source_path="d.pdf", sheet_type="CG", template=TemplateFamily.MAIN,
        text_layer=TextLayer.NATIVE_TEXT, extraction_confidence=1.0,
        title_block={"job_number": _cell("8601", x=10, y=10), "customer": _cell("X", x=10, y=30),
                     "drawing_number": _cell("8600-011-CG", x=10, y=50), "scale": _cell("NTS", x=10, y=70)},
    )
    r = evaluate_document([s], _ctx(), RULES)
    cj = [f for f in r.all_findings if f.rule_id == "CONTAM-JOB"]
    assert len(cj) == 1


def test_vector_only_sheet_never_clean():
    s = Sheet(page_no=0, source_path="v.pdf", sheet_type="I", template=TemplateFamily.MAIN,
              text_layer=TextLayer.VECTOR_ONLY, extraction_confidence=0.3,
              text_spans=[TextSpan(text="X", bbox=BBox(x0=0, y0=0, x1=5, y1=5), source="ocr")])
    r = evaluate_document([s], _ctx(), RULES)
    assert not r.is_clean
    assert r.document_status is not Status.PASS
    assert any(o.rule_id == "extraction.confidence" for p in r.page_reports for o in p.outcomes)


def test_bom_item_gap_flagged():
    s = _clean_sheet()
    s.bom_rows = [BomRow(row_no=n, cells={"item": _cell(str(n)), "description": _cell("p"),
                  "part_no": _cell("x")}, bbox=BBox(x0=0, y0=n, x1=9, y1=n + 8)) for n in (1, 2, 4)]
    r = evaluate_document([s], _ctx(), RULES)
    assert any(f.rule_id == "IC-BOM-ITEM-SEQ" for f in r.all_findings)


def test_intrinsic_without_job_number_needs_review():
    # No job number -> contamination cannot run -> tainting NEEDS_REVIEW (not clean).
    r = evaluate_document([_clean_sheet()], JobContext(), RULES)
    assert not r.is_clean
    assert any(f.rule_id == "CONTAM-JOB" and f.status is Status.NEEDS_REVIEW
               for f in r.all_findings)


def test_manual_provider_loads_job_yaml():
    ctx = load_job_context("corpus/job8601.yaml")
    assert ctx.job_number == "8601"
    assert ctx.customer == "CAPE ELECTRIC"


def test_fab_prefixed_drawing_number_is_checked_not_silently_passed():
    """REGRESSION: an anchored 4-digit match skipped FAB drawing numbers like
    'A-8601-141' entirely and recorded PASS without checking."""
    s = _clean_sheet()
    s.title_block["drawing_number"] = _cell("A-8576-141", x=10, y=50)
    r = evaluate_document([s], _ctx(), RULES)
    cj = [f for f in r.all_findings if f.rule_id == "CONTAM-JOB"]
    assert cj, "foreign job in a prefixed drawing number must not pass silently"
    assert any(f.found == "8576" for f in cj)


def test_unreadable_job_field_is_needs_review_not_pass():
    s = _clean_sheet()
    s.title_block["drawing_number"] = _cell("SEE SHEET", x=10, y=50)
    r = evaluate_document([s], _ctx(), RULES)
    assert not r.is_clean
    assert any(f.rule_id == "CONTAM-JOB" and f.status is Status.NEEDS_REVIEW
               for f in r.all_findings)
