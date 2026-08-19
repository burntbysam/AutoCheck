"""What Sam's canary run proved was NOT being checked (2026-08-19).

Sam ran the whole 61-drawing job against a deliberately wrong job context —
job 1337, customer TEST CUST — so that every field AutoCheck actually compares
would light up and every field it ignores would stay dark. Definitive result:
on readable drawing sheets only ``job_number`` and ``drawing_number`` fired.
Three fields sat dark while carrying values that contradicted the canaries:

  * DISCRETE JOB NUMBERS — never extracted, never scanned. Its CAL tags were
    only ever caught by the OCR fallback on vector-only sheets.
  * CUST / CUSTOMER P.O. No. / FOR — POPULATED was checked, but never that
    the value MATCHES what AutoCheck was given.

Sam named the first gap directly; asked about the other three, he decided all
of them: the sheet's field must match the value given to AutoCheck. Measured
before building: all 38 readable REV 2 sheets extract these fields cleanly and
every one matches the job values character-for-character, so the rules cost no
noise on a correct job.
"""

import pytest

from autocheck.extract.document import extract_document
from autocheck.models import JobContext, Status
from autocheck.rules.engine import evaluate_document
from autocheck.rules.loader import load_rules

A5 = "corpus/known_good/8601-131-A5 REV 2 SHT 1 OF 1.pdf"
CG = "corpus/known_good/8601-011-CG REV 2 SHT 1 OF 1.pdf"
VECTOR = "corpus/known_good/8601-200-I REV 1 SHT 1 OF 1.pdf"

FULL_CTX = dict(job_number="8601", customer="CAPE ELECTRIC",
                project_name="FRANKLIN FARMS 2", customer_po="S203726167")


def _outcomes(report, rule_id):
    return [o for pr in report.page_reports for o in pr.outcomes
            if o.rule_id == rule_id]


def _findings(report, rule_id):
    return [o.finding for o in _outcomes(report, rule_id) if o.finding]


# --------------------------------------------------------------------------- #
# DISCRETE JOB NUMBERS is extracted
# --------------------------------------------------------------------------- #
class TestDiscreteJobNumbersAreExtracted:
    def test_the_field_is_read_from_a_real_sheet(self):
        sheets = extract_document(A5)
        cell = sheets[0].title_block.get("discrete_jobs")
        assert cell is not None, "DISCRETE JOB NUMBERS was not extracted"
        assert cell.value.startswith("CAL8601N")
        assert cell.bbox is not None, "markup needs a box to land on"

    def test_the_comma_list_is_not_truncated_at_the_label_column(self):
        """011-CG prints the list as six separate comma tokens spanning well
        past the label's x-column; value_below alone keeps only the first
        three. Measured: tokens sit ~2 pt apart, the next title-block cell a
        30-60 pt gutter away."""
        sheets = extract_document(CG)
        cell = sheets[0].title_block.get("discrete_jobs")
        assert cell is not None
        for tag in ("021CG", "031CG", "041CG", "051CG", "061CG"):
            assert tag in cell.value, (
                f"{tag} lost — the list was truncated at the label column")


# --------------------------------------------------------------------------- #
# ... and CONTAM-JOB actually scans it on a READABLE sheet
# --------------------------------------------------------------------------- #
class TestForeignDiscreteJobTagsAreFlagged:
    def _eval(self, sheets, **ctx):
        return evaluate_document(sheets, JobContext(**ctx), load_rules())

    def test_the_canary_scenario_lights_up_discrete_jobs(self):
        """The exact run Sam performed: a readable sheet checked against job
        1337. The CAL8601 tags must now be flagged like every other job-bearing
        field — before this fix the field was invisible to the rule."""
        report = self._eval(extract_document(A5), job_number="1337")
        hits = [f for f in _findings(report, "CONTAM-JOB")
                if "DISCRETE" in f.message]
        assert hits, "the DISCRETE JOB NUMBERS field was not checked"
        assert hits[0].found == "8601"
        assert hits[0].status is Status.FAIL

    def test_a_foreign_tag_among_correct_ones_is_caught(self):
        """The realistic error is one wrong tag in an otherwise correct list —
        the same near-miss shape as 202-I's MATERIAL # 8602."""
        sheets = extract_document(A5)
        cell = sheets[0].title_block["discrete_jobs"]
        cell.value = "CAL8601N131A,141A CAL8602N151A"
        report = self._eval(sheets, job_number="8601")
        hits = [f for f in _findings(report, "CONTAM-JOB")
                if "DISCRETE" in f.message]
        assert len(hits) == 1
        assert hits[0].found == "8602"

    def test_correct_discrete_jobs_stay_silent(self):
        """False-positive guard: the real clean sheet, the real job."""
        report = self._eval(extract_document(CG), **FULL_CTX)
        assert _findings(report, "CONTAM-JOB") == []

    def test_an_unparseable_populated_field_is_needs_review(self):
        """A job code we cannot read out of a populated field is a check we
        did not perform — same contract as the other identity fields."""
        sheets = extract_document(A5)
        sheets[0].title_block["discrete_jobs"].value = "SEE NOTE ON SHEET"
        report = self._eval(sheets, **FULL_CTX)
        hits = [f for f in _findings(report, "CONTAM-JOB")
                if "DISCRETE" in f.message]
        assert len(hits) == 1
        assert hits[0].status is Status.NEEDS_REVIEW


# --------------------------------------------------------------------------- #
# CUST / CUSTOMER P.O. / FOR must MATCH the values given to AutoCheck
# --------------------------------------------------------------------------- #
class TestTitleBlockFieldsMustMatchTheJob:
    CASES = [
        ("TB-CUSTOMER-MATCHES", "customer", "TEST CUST", "CAPE ELECTRIC"),
        ("TB-PO-MATCHES", "customer_po", "PO-000000", "S203726167"),
        ("TB-PROJECT-MATCHES", "project_name", "WRONG SITE", "FRANKLIN FARMS 2"),
    ]

    def _run(self, sheets=None, **ctx):
        return evaluate_document(sheets or extract_document(A5),
                                 JobContext(**ctx), load_rules())

    def test_matching_values_pass(self):
        report = self._run(**FULL_CTX)
        for rule_id, *_ in self.CASES:
            out = _outcomes(report, rule_id)
            assert len(out) == 1, f"{rule_id} did not run"
            assert out[0].status is Status.PASS
            assert out[0].finding is None

    @pytest.mark.parametrize("rule_id,ctx_field,canary,printed", CASES)
    def test_a_wrong_value_fails_naming_both(self, rule_id, ctx_field,
                                             canary, printed):
        ctx = dict(FULL_CTX, **{ctx_field: canary})
        out = _outcomes(self._run(**ctx), rule_id)
        assert len(out) == 1 and out[0].status is Status.FAIL
        f = out[0].finding
        assert canary in f.message and printed in f.message
        assert f.bbox is not None, "must be boxed on the drawing"

    def test_case_and_spacing_are_not_errors(self):
        ctx = dict(FULL_CTX, customer="  cape   electric ")
        out = _outcomes(self._run(**ctx), "TB-CUSTOMER-MATCHES")
        assert out[0].status is Status.PASS

    def test_a_value_not_given_is_a_skip_not_a_pass(self):
        ctx = {k: v for k, v in FULL_CTX.items() if k != "customer_po"}
        out = _outcomes(self._run(**ctx), "TB-PO-MATCHES")
        assert out[0].status is Status.NEEDS_REVIEW
        assert "missing reference data" in (out[0].skipped_reason or "")

    def test_a_missing_field_on_a_readable_sheet_is_needs_review(self):
        """FOR and CUSTOMER P.O. have no POPULATED rule, so a match rule that
        stayed silent on an absent field would be the hollow pass in a fourth
        costume: a readable sheet with the field missing would read clean."""
        sheets = extract_document(A5)
        sheets[0].title_block.pop("project_name")
        out = _outcomes(self._run(sheets, **FULL_CTX), "TB-PROJECT-MATCHES")
        assert len(out) == 1
        assert out[0].status is Status.NEEDS_REVIEW
        assert out[0].finding is not None
        assert "Could not read" in out[0].finding.message

    def test_an_unreadable_sheet_does_not_gain_three_more_notes(self):
        """A vector-only sheet already says loudly that it was not read; three
        more per-field notes would repeat the same instruction — the 151-A1
        noise lesson. The engine's readability gate turns the silent result
        into a NEEDS_REVIEW skip, so nothing can pass through this quietness."""
        report = self._run(extract_document(VECTOR), **FULL_CTX)
        for rule_id, *_ in self.CASES:
            for o in _outcomes(report, rule_id):
                assert o.status is Status.NEEDS_REVIEW
                assert o.finding is None, (
                    f"{rule_id} added a redundant note to an unreadable sheet")

    def test_they_do_not_touch_fab_documents(self):
        """The fab form has its own customer rule with document scope."""
        report = self._run(
            extract_document("corpus/known_good/8601-141F REV 1.pdf"),
            **FULL_CTX)
        for rule_id, *_ in self.CASES:
            assert _outcomes(report, rule_id) == []
