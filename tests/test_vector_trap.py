"""The vector-text trap — the most dangerous failure mode in this project.

A CAD export can draw every glyph as line geometry. A naive text search returns
nothing and the page passes as "clean". These tests lock the gate shut, including
the HYBRID case (real-text title block + geometry body) that an absolute
character-count threshold let through: independent verification demonstrated a
vector-only sheet with three wrong-job errors earning a full clean stamp.
"""

import fitz
import pytest

from autocheck.ingest.classify import classify_text_layer
from autocheck.models import TextLayer
from autocheck.extract.document import extract_document
from autocheck.rules.engine import evaluate_document
from autocheck.rules.loader import load_rules
from autocheck.reference.context import load_job_context

TRAP_PDF = "corpus/known_bad/8601-205-I REV 1 SHT 1 OF 1.pdf"
NATIVE_PDFS = [
    "corpus/known_good/8601-011-CG REV 2 SHT 1 OF 1.pdf",
    "corpus/known_good/8601-131-A5 REV 2 SHT 1 OF 1.pdf",
    "corpus/known_good/8601-141F REV 1.pdf",
]


def test_trap_page_classified_vector_only():
    doc = fitz.open(TRAP_PDF)
    assert classify_text_layer(doc[0]) is TextLayer.VECTOR_ONLY
    doc.close()


@pytest.mark.parametrize("path", NATIVE_PDFS)
def test_native_pages_not_misclassified(path):
    doc = fitz.open(path)
    assert classify_text_layer(doc[0]) is TextLayer.NATIVE_TEXT
    doc.close()


def _hybrid(tmp_path):
    """Real 205-I (wrong-job content in geometry) + a native-text title block.

    This is what an AutoCAD export looks like when the title block uses TrueType
    fonts (exported as real text) and the body uses SHX fonts (exported as
    geometry). It carries enough characters to clear any fixed threshold.
    """
    out = tmp_path / "hybrid.pdf"
    doc = fitz.open(TRAP_PDF)
    doc[0].insert_textbox(
        fitz.Rect(60, 540, 760, 600),
        "PROJECT NUMBER: 8601  CUST: CAPE ELECTRIC  FOR: FRANKLIN FARMS 2  "
        "CUSTOMER P.O. No. S203726167  DWG 8601-205-I  REV 1  SCALE NTS  "
        "DWG SIZE A  SHEET 1 OF 1  NOTES: ALL DIMENSIONS ARE IN INCHES "
        "UNLESS OTHERWISE SPECIFIED.",
        fontsize=7, fontname="helv")
    doc.save(out)
    doc.close()
    return out


def test_hybrid_page_is_not_trusted(tmp_path):
    path = _hybrid(tmp_path)
    doc = fitz.open(path)
    page = doc[0]
    # It clears an absolute character threshold...
    assert len(page.get_text().strip()) > 200
    # ...and must still be refused, because the real content is geometry.
    assert classify_text_layer(page) is TextLayer.VECTOR_ONLY
    doc.close()


def test_hybrid_page_never_earns_a_clean_stamp(tmp_path):
    path = _hybrid(tmp_path)
    ctx = load_job_context("corpus/job8601.yaml")
    report = evaluate_document(extract_document(str(path)), ctx, load_rules())
    assert not report.is_clean, "a vector-only sheet must never pass as clean"


def test_real_trap_sheet_never_earns_a_clean_stamp():
    ctx = load_job_context("corpus/job8601.yaml")
    report = evaluate_document(extract_document(TRAP_PDF), ctx, load_rules())
    assert not report.is_clean


# --------------------------------------------------------------------------- #
# The corpus harness must assert the trap itself, not just diff expectations
# --------------------------------------------------------------------------- #
class TestHarnessAssertsTheTrapStructurally:
    """Independent verification found the corpus harness only diffed findings
    against expected/*.json — so a regression that let an unreadable sheet read
    clean would have been caught only if the expectation file happened to
    disagree. The expectation file is data and can itself be wrong.
    """

    def _report(self, text_layer, template, status):
        # page_status is derived from FINDINGS, not from outcome statuses, so a
        # non-PASS page needs a real finding attached.
        from autocheck.models import (CheckOutcome, DocumentReport, Finding,
                                      PageReport, Region, Severity, Status,
                                      TemplateFamily, TextLayer)
        page = PageReport(page_no=0, sheet_type="I", template=template,
                          text_layer=text_layer)
        finding = None
        if status is not Status.PASS:
            finding = Finding(rule_id="X", title="t", severity=Severity.WARNING,
                              status=status, page_no=0, region=Region.UNKNOWN,
                              sheet_type="I", message="m")
        page.outcomes.append(
            CheckOutcome(rule_id="X", page_no=0, status=status, finding=finding))
        return DocumentReport(source_path="x.pdf", page_reports=[page])

    def test_a_vector_only_page_that_passed_is_a_violation(self):
        from autocheck.models import Status, TemplateFamily, TextLayer
        from autocheck.verify import vector_trap_violations
        r = self._report(TextLayer.VECTOR_ONLY, TemplateFamily.MAIN, Status.PASS)
        v = vector_trap_violations(r)
        assert v and "vector_only" in v[0]

    def test_an_unknown_template_that_passed_is_a_violation(self):
        from autocheck.models import Status, TemplateFamily, TextLayer
        from autocheck.verify import vector_trap_violations
        r = self._report(TextLayer.NATIVE_TEXT, TemplateFamily.UNKNOWN, Status.PASS)
        assert vector_trap_violations(r)

    def test_a_vector_only_page_under_review_is_fine(self):
        from autocheck.models import Status, TemplateFamily, TextLayer
        from autocheck.verify import vector_trap_violations
        r = self._report(TextLayer.VECTOR_ONLY, TemplateFamily.MAIN,
                         Status.NEEDS_REVIEW)
        assert vector_trap_violations(r) == []

    def test_a_normal_clean_native_page_is_fine(self):
        from autocheck.models import Status, TemplateFamily, TextLayer
        from autocheck.verify import vector_trap_violations
        r = self._report(TextLayer.NATIVE_TEXT, TemplateFamily.MAIN, Status.PASS)
        assert vector_trap_violations(r) == []
