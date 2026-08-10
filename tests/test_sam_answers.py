"""Two business rules Sam decided on 2026-08-07, after being asked directly.

Neither was invented. Both had been raised, left open, and deliberately not
built until he answered — the standing instruction is to ask rather than make
up a rule about his process.
"""

import fitz
import pytest

from autocheck.ingest.classify import classify_sheet, is_familiar_sheet_type
from autocheck.models import JobContext, Status, TemplateFamily
from autocheck.rules.engine import evaluate_document
from autocheck.rules.loader import load_rules


# --------------------------------------------------------------------------- #
# "The F suffixes denote a BOM. The rest of the documents should be drawings."
# --------------------------------------------------------------------------- #
class TestAnFIsABomAndEverythingElseIsADrawing:
    """Job 8601 has TWENTY-FOUR distinct drawing-number suffixes and the code
    listed seven. Nothing broke, because a page with readable text never
    consults the list — the template is read from the page's own content. But a
    sheet that is BOTH an unlisted suffix AND vector-only would classify UNKNOWN
    and skip the main title-block rules. Every vector-only sheet in that job
    happened to be an I or an A1, so we were covered by luck, not by design.
    """

    def _blank_page(self):
        """A page with NO text — the only case that reaches the suffix
        fallback."""
        doc = fitz.open()
        page = doc.new_page(width=792, height=612)
        page.draw_line(fitz.Point(10, 10), fitz.Point(700, 500))
        return page

    @pytest.mark.parametrize("suffix", ["EA", "EA1", "EA2", "EF", "GA", "AA",
                                        "JB1", "JB2", "JB4", "JO1", "JO2",
                                        "JO3", "JO4", "NA1", "NA2", "NC"])
    def test_an_unlisted_drawing_suffix_is_still_a_drawing(self, suffix):
        page = self._blank_page()
        template, sheet_type, _ = classify_sheet(
            page, f"8601-131-{suffix} REV 1 SHT 1 OF 1.pdf")
        assert sheet_type == suffix
        assert template is TemplateFamily.MAIN, (
            f"{suffix} classified {template} - the main title-block rules "
            f"would be skipped on a vector-only sheet of this type")

    def test_an_f_suffix_is_still_a_bill_of_material(self):
        page = self._blank_page()
        template, sheet_type, _ = classify_sheet(page, "8601-141F REV 1.pdf")
        assert sheet_type == "F"
        assert template is TemplateFamily.FAB

    def test_a_file_with_no_drawing_number_is_still_unknown(self):
        """"Not F means drawing" must not promote a file we could not parse at
        all. Genuinely unknown has to stay unknown, or the vector-text trap
        loses a gate."""
        page = self._blank_page()
        template, sheet_type, _ = classify_sheet(page, "scan0001.pdf")
        assert sheet_type == "UNKNOWN"
        assert template is TemplateFamily.UNKNOWN

    def test_page_content_still_wins_over_the_filename(self):
        """The fallback is only for pages with no text. A readable page must be
        classified on what it actually says."""
        doc = fitz.open()
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 100), "Bill of Material", fontname="helv", fontsize=12)
        page.insert_text((72, 120), "QR-4.04.16 Rev. 4(b)", fontname="helv", fontsize=10)
        template, _st, _ = classify_sheet(page, "8601-131-CG REV 1 SHT 1 OF 1.pdf")
        assert template is TemplateFamily.FAB, "page content must win"

    def test_familiar_types_are_reported_separately_from_classification(self):
        """Sam noted the drawings vary (internal vs customer prints, sizes,
        content). Classification no longer depends on the list, but an
        unfamiliar type is still worth surfacing rather than passing silently."""
        assert is_familiar_sheet_type("EA")
        assert is_familiar_sheet_type("F")
        assert not is_familiar_sheet_type("ZZ9")


# --------------------------------------------------------------------------- #
# "The customer field should match the customer given to AutoCheck."
# --------------------------------------------------------------------------- #
class TestTheFabCustomerMustMatchTheJob:
    FAB = "corpus/known_good/8601-141F REV 1.pdf"

    def _run(self, ctx):
        from autocheck.extract.document import extract_document
        return evaluate_document(extract_document(self.FAB), ctx, load_rules())

    def _outcomes(self, report):
        return [o for pr in report.page_reports for o in pr.outcomes
                if o.rule_id == "FAB-CUSTOMER-MATCHES"]

    def test_it_is_asked_once_per_document_not_once_per_page(self):
        """THE reason this rule is document-scoped. The form prints Customer:
        only on the second-to-last page, so a per-page rule would raise a false
        note on every other page - about seventy across job 8601."""
        report = self._run(JobContext(job_number="8601", customer="CAPE ELECTRIC"))
        assert len(report.page_reports) > 1, "fixture must be a multi-page set"
        assert len(self._outcomes(report)) == 1, (
            "one outcome per document, not one per page")

    def test_the_right_customer_passes(self):
        report = self._run(JobContext(job_number="8601", customer="CAPE ELECTRIC"))
        out = self._outcomes(report)[0]
        assert out.status is Status.PASS
        assert out.finding is None

    def test_case_and_spacing_are_not_errors(self):
        report = self._run(JobContext(job_number="8601", customer="  cape   electric "))
        assert self._outcomes(report)[0].status is Status.PASS

    def test_a_different_customer_fails(self):
        report = self._run(JobContext(job_number="8601", customer="ACME POWER"))
        out = self._outcomes(report)[0]
        assert out.status is Status.FAIL
        assert out.finding is not None
        assert "CAPE ELECTRIC" in out.finding.message
        assert "ACME POWER" in out.finding.message
        assert out.finding.bbox is not None, "must be boxed on the drawing"

    def test_the_finding_lands_on_the_page_that_carries_the_field(self):
        report = self._run(JobContext(job_number="8601", customer="ACME POWER"))
        f = self._outcomes(report)[0].finding
        # 141F is a 7-page set (6 drawing pages + our summary); the field is on
        # the last drawing page, never page 1.
        assert f.page_no > 0, "markup must not be dumped on page 1"

    def test_no_customer_given_is_never_a_pass(self):
        """Extrinsic data absent -> NEEDS_REVIEW. The correctness principle."""
        report = self._run(JobContext(job_number="8601"))
        out = self._outcomes(report)[0]
        assert out.status is Status.NEEDS_REVIEW
        assert out.status is not Status.PASS

    def test_a_set_with_no_customer_field_anywhere_is_not_a_pass(self):
        """A field we never found is a check we did not perform."""
        from autocheck.extract.document import extract_document
        sheets = extract_document(self.FAB)
        for s in sheets:
            s.title_block.pop("customer", None)
        report = evaluate_document(
            sheets, JobContext(job_number="8601", customer="CAPE ELECTRIC"),
            load_rules())
        out = self._outcomes(report)[0]
        assert out.status is Status.NEEDS_REVIEW
        assert out.finding is not None
        assert "Could not find the Customer field" in out.finding.message

    def test_it_does_not_touch_main_template_drawings(self):
        """Scoped to the fab form. A main drawing must not acquire it."""
        from autocheck.extract.document import extract_document
        report = evaluate_document(
            extract_document("corpus/known_good/8601-131-A5 REV 2 SHT 1 OF 1.pdf"),
            JobContext(job_number="8601", customer="CAPE ELECTRIC"), load_rules())
        assert self._outcomes(report) == []


# --------------------------------------------------------------------------- #
# Surfacing an unfamiliar sheet type must actually REACH the user
# --------------------------------------------------------------------------- #
class TestUnfamiliarSheetTypesAreSurfaced:
    """`is_familiar_sheet_type` shipped as DEAD CODE: it existed, it was
    tested, and nothing in the product ever called it. The claim made to Sam
    was that an unfamiliar type would be surfaced rather than pass silently —
    and it would not have been.

    Same shape as `on_close` being written without `root.protocol` wiring it
    up. A helper nobody calls is a promise nobody keeps.
    """

    def _report(self, sheet_type):
        from autocheck.models import (DocumentReport, PageReport,
                                      TemplateFamily, TextLayer)
        r = DocumentReport(source_path=f"8601-131-{sheet_type}.pdf")
        r.page_reports.append(PageReport(
            page_no=0, sheet_type=sheet_type, template=TemplateFamily.MAIN,
            text_layer=TextLayer.NATIVE_TEXT))
        return r

    def _summary(self, sheet_type):
        from autocheck.report.run_summary import build_run_summary
        return build_run_summary([self._report(sheet_type)], ["SOME-RULE"], [])

    def test_a_new_sheet_type_is_named_in_the_run_summary(self):
        out = self._summary("ZZ9")
        assert "Sheet types not seen before" in out, out
        assert "ZZ9" in out

    def test_a_known_sheet_type_produces_no_such_section(self):
        """A section that always prints is one nobody reads — the lesson the
        PARTIAL banner already taught."""
        out = self._summary("CG")
        assert "Sheet types not seen before" not in out

    def test_every_sheet_type_in_job_8601_is_already_familiar(self):
        """The list was seeded from a real job; if this fails, the seed is
        wrong and every run would carry a spurious section."""
        for st in ["A", "A1", "A5", "AA", "CF", "CG", "EA", "EA1", "EA2", "EF",
                   "F", "GA", "I", "JB1", "JB2", "JB3", "JB4", "JO1", "JO2",
                   "JO3", "JO4", "NA1", "NA2", "NC"]:
            assert is_familiar_sheet_type(st), st

    def test_an_unparseable_sheet_type_is_not_reported_as_a_new_type(self):
        """UNKNOWN means we could not read a drawing number at all. That is
        already reported as an unreadable sheet; calling it a new sheet TYPE
        would be a second, misleading alarm for the same thing."""
        assert "Sheet types not seen before" not in self._summary("UNKNOWN")
