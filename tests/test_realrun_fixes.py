"""Regressions from the first real production run (61 drawings, job 8601).

Everything here was found by Sam running the shipped Windows build against a
whole job, not by the corpus. The corpus had been reporting "3/4 passing" for
weeks while the one drawing with known errors detected NONE of them.
"""

import fitz
import pytest

from autocheck.extract.ocr import normalize_ocr_text
from autocheck.report.annotate import _note_origin_beside, _ICON
from autocheck.report.writer import _looks_locked, _save_copy
from autocheck.rules.conditions import identity_tokens


# --------------------------------------------------------------------------- #
# Contamination identity tokens (the vector-only sheets got NO content check)
# --------------------------------------------------------------------------- #
class TestIdentityTokens:
    """8601-205-I carries "8600" three times where it should read "8601"."""

    def _codes(self, text, job="8601"):
        return [c for _kind, c, _off in identity_tokens(text, job)]

    def test_finds_a_foreign_drawing_number(self):
        assert self._codes("8600-205-I") == ["8600"]

    def test_finds_a_foreign_code_in_a_cal_tag(self):
        assert self._codes("CAL8600N071CG,") == ["8600"]

    def test_finds_a_bare_foreign_job_code(self):
        assert self._codes("8600") == ["8600"]

    def test_the_sheets_own_correct_job_is_still_reported_for_comparison(self):
        # identity_tokens reports codes; the caller filters out == job.
        assert self._codes("8601-205-I") == ["8601"]

    def test_a_material_alloy_is_not_a_job_number(self):
        """3003 is an aluminium alloy and appears three times on 8601-201-I.
        A naive 'any 4-digit token' rule flags it and cries wolf."""
        assert self._codes("3003,") == []

    def test_autochecks_own_stamp_date_is_not_a_job_number(self):
        """Every sheet AutoCheck has already stamped carries a 4-digit year."""
        assert self._codes("07/20/2026") == []
        assert self._codes("5/21/26") == []

    def test_a_dimension_is_not_a_job_number(self):
        assert self._codes("0.375") == []
        assert self._codes("1100182") == []

    def test_ocr_dash_variants_are_recognised_as_a_drawing_number(self):
        """Tesseract reads the hyphens in 8600-205-I as em dashes.

        Unnormalised, the code is still caught - but only by the weak
        bare-token path, which means the note calls it a "job number" and the
        catch depends entirely on it being in the job's numeric family. A
        foreign job outside the family (say 7412-205-I) would be missed
        outright. Normalising restores the strong drawing-number context.
        """
        raw = "8600—205—I"
        assert [k for k, _c, _o in identity_tokens(raw, "8601")] == ["job number"]
        assert [k for k, _c, _o in identity_tokens(normalize_ocr_text(raw), "8601")] \
            == ["drawing number"]
        # The case that only works once dashes are normalised:
        assert self._codes("7412—205—I") == []
        assert self._codes(normalize_ocr_text("7412—205—I")) == ["7412"]

    def test_job_family_follows_the_job_number_not_a_hardcoded_8(self):
        """A 9xxx job must get the same treatment; nothing is pinned to 8."""
        assert self._codes("9500", job="9501") == ["9500"]
        assert self._codes("3003", job="9501") == []


# --------------------------------------------------------------------------- #
# Note icons must not cover the text they flag
# --------------------------------------------------------------------------- #
class TestNotePlacement:
    def _page(self, w=1224, h=792):
        doc = fitz.open()
        return doc.new_page(width=w, height=h)

    def test_icon_sits_clear_of_the_box(self):
        page = self._page()
        box = fitz.Rect(600, 550, 700, 565)
        x, y = _note_origin_beside(page, box)
        icon = fitz.Rect(x, y, x + _ICON, y + _ICON)
        assert not icon.intersects(box), "note icon covers the flagged text"

    def test_icon_stays_on_the_page_when_the_box_hugs_the_left_edge(self):
        page = self._page()
        box = fitz.Rect(1, 550, 60, 565)
        x, y = _note_origin_beside(page, box)
        icon = fitz.Rect(x, y, x + _ICON, y + _ICON)
        assert page.rect.contains(icon)
        assert not icon.intersects(box)

    def test_icon_stays_on_the_page_when_the_box_spans_the_full_width(self):
        page = self._page()
        box = fitz.Rect(1, 400, 1223, 420)
        x, y = _note_origin_beside(page, box)
        icon = fitz.Rect(x, y, x + _ICON, y + _ICON)
        assert page.rect.contains(icon)
        assert not icon.intersects(box)

    def test_icon_stays_on_the_page_for_a_box_in_the_bottom_right_corner(self):
        page = self._page()
        box = fitz.Rect(1150, 750, 1220, 788)
        x, y = _note_origin_beside(page, box)
        icon = fitz.Rect(x, y, x + _ICON, y + _ICON)
        assert page.rect.contains(icon)


# --------------------------------------------------------------------------- #
# A drawing must not be lost because its previous output is open in a viewer
# --------------------------------------------------------------------------- #
class _FzErrorSystem(RuntimeError):
    """Stands in for MuPDF's error type, which is what Windows surfaces."""


class TestLockedOutput:
    def test_recognises_the_windows_lock_message(self):
        assert _looks_locked(_FzErrorSystem(
            r"code=2: cannot remove file 'C:\Users\x\out.pdf': Permission denied"))
        assert _looks_locked(_FzErrorSystem(
            "The process cannot access the file because it is being used by "
            "another process"))
        assert _looks_locked(PermissionError(13, "Permission denied"))

    def test_does_not_mistake_a_real_failure_for_a_lock(self):
        assert not _looks_locked(RuntimeError("cannot open broken document"))

    def test_saves_under_the_next_free_name_instead_of_losing_the_drawing(self, tmp_path):
        doc = fitz.open()
        doc.new_page()
        target = tmp_path / "out.pdf"
        real = doc.save

        def flaky(path, **kw):
            if str(path) == str(target):
                raise _FzErrorSystem(
                    f"code=2: cannot remove file '{path}': Permission denied")
            return real(path, **kw)

        doc.save = flaky
        path, note = _save_copy(doc, target)
        assert path.name == "out (2).pdf"
        assert path.exists()
        assert note and "open in another program" in note

    def test_an_unrelated_save_failure_is_not_swallowed(self, tmp_path):
        doc = fitz.open()
        doc.new_page()

        def boom(path, **kw):
            raise RuntimeError("disk on fire")

        doc.save = boom
        with pytest.raises(RuntimeError, match="disk on fire"):
            _save_copy(doc, tmp_path / "z.pdf")

    def test_a_normal_save_reports_no_note(self, tmp_path):
        doc = fitz.open()
        doc.new_page()
        path, note = _save_copy(doc, tmp_path / "fine.pdf")
        assert path.name == "fine.pdf" and note is None


# --------------------------------------------------------------------------- #
# BOM row 1 must not be swallowed by a stray label on the header line
# --------------------------------------------------------------------------- #
class TestBomFirstRow:
    """The worst kind of bug: AutoCheck accusing a correct drawing.

    On 8601-011-CF a dimension callout ("27\"") printed beside the BOM was
    grouped onto the header line by pure geometry. That dragged the header's
    bottom edge below the first data row, so BOM row 1 was never read, and
    IC-BOM-ITEM-SEQ reported "Item number(s) 1 are missing from the sequence"
    on a drawing where item 1 is plainly present. It was one of only two FAILs
    in the entire 61-drawing production run, and it was wrong.
    """

    # Coordinates measured off the real 8601-011-CF, so the fixture reproduces
    # the actual failure rather than an imagined one:
    #   header labels  y0=556.97  y1=562.94   (6pt)
    #   stray '27"'    y0=552.01  y1=568.08   (16pt tall, x=892, out in the view)
    #   BOM row 1      y0=564.89  y1=570.86
    # The stray overlaps the header vertically, so line grouping absorbs it and
    # the line's y1 (568.08) lands BELOW row 1's y0 (564.89).
    _COLS = (1159.76, 1175.24, 1197.92, 1221.08, 1331.60, 1470.68)

    def _sheet_pdf(self, tmp_path, stray: bool):
        doc = fitz.open()
        page = doc.new_page(width=1584, height=1224)
        for x, t in zip(self._COLS,
                        ("#", "A/S/M", "QTY.", "U/M", "DESCRIPTION",
                         "DWG. or PART No.")):
            page.insert_text((x, 561.8), t, fontsize=6)
        if stray:
            page.insert_text((892.04, 564.8), '27"', fontsize=16)
        rows = [
            ("1", "S", "12", "EA", "FLEX CONNECTOR, 1200MCM", "8601-202-I"),
            ("2", "S", "24", "EA", "BOLT,HH,SS,1/2-13X4-1/4", "CAL95005256"),
            ("3", "S", "18", "EA", "BOLT,HH,SS,1/2-13X2-1/2", "CAL95005235"),
        ]
        for i, r in enumerate(rows):
            for x, t in zip(self._COLS, r):
                page.insert_text((x, 569.7 + i * 8), t, fontsize=6)
        p = tmp_path / f"bom_{'stray' if stray else 'clean'}.pdf"
        doc.save(str(p))
        doc.close()
        return p

    def test_the_fixture_reproduces_the_real_geometry(self, tmp_path):
        """Guard the guard: if the stray no longer lands on the header line,
        these tests stop testing anything and would quietly pass forever."""
        from autocheck.extract.bom import (_find_main_header, _header_bottom,
                                           group_lines, load_words)
        doc = fitz.open(self._sheet_pdf(tmp_path, stray=True))
        try:
            header = _find_main_header(group_lines(load_words(doc[0])))
            assert any(w.text == '27"' for w in header.words), \
                "the stray label did not join the header line"
            assert _header_bottom(header) < header.y1, \
                "the stray label did not inflate the header line's bottom edge"
        finally:
            doc.close()

    def _rows(self, path):
        from autocheck.extract.bom import extract_main_bom
        doc = fitz.open(path)
        try:
            return extract_main_bom(doc[0])
        finally:
            doc.close()

    def test_reads_row_one_without_a_stray_label(self, tmp_path):
        rows = self._rows(self._sheet_pdf(tmp_path, stray=False))
        assert [r.row_no for r in rows][:3] == [1, 2, 3]

    def test_reads_row_one_despite_a_stray_label_on_the_header_line(self, tmp_path):
        rows = self._rows(self._sheet_pdf(tmp_path, stray=True))
        assert [r.row_no for r in rows][:3] == [1, 2, 3], (
            "BOM row 1 was swallowed by a drawing label sharing the header's line"
        )

    def test_the_sequence_rule_does_not_cry_wolf(self, tmp_path):
        """End to end: no 'item 1 is missing' on a drawing that has item 1."""
        from autocheck.extract.bom import extract_main_bom
        from autocheck.models import Sheet, TemplateFamily, TextLayer
        from autocheck.rules.conditions import bom_item_sequence

        doc = fitz.open(self._sheet_pdf(tmp_path, stray=True))
        rows = extract_main_bom(doc[0])
        doc.close()
        sheet = Sheet(source_path="synthetic.pdf", page_no=0, sheet_type="CF",
                      template=TemplateFamily.MAIN,
                      text_layer=TextLayer.NATIVE_TEXT, bom_rows=rows)
        res = bom_item_sequence(sheet, None, {"_rule_id": "IC-BOM-ITEM-SEQ",
                                              "message": "x"}, None)
        assert res.findings == [], f"false positive: {[f.message for f in res.findings]}"


# --------------------------------------------------------------------------- #
# FAB sheets: the largest category in the real run, previously unchecked
# --------------------------------------------------------------------------- #
FAB = "corpus/known_good/8601-141F REV 1.pdf"


class TestFabSheets:
    """13 of the 61 drawings were FAB. Not one was substantively checked."""

    def test_the_item_number_column_is_read(self):
        from autocheck.extract.document import extract_document
        sheets = extract_document(FAB)
        page1 = sheets[0]
        items = [r.cells["item_no"].value for r in page1.bom_rows
                 if "item_no" in r.cells]
        assert len(items) > 30, f"only {len(items)} item numbers read"
        assert "A.0100" in items and "A.0110" in items

    def test_a_dimension_does_not_masquerade_as_an_item_number(self):
        """'27 3/8\"' sits at the item column's edge and used to be captured."""
        from autocheck.extract.document import extract_document
        for sheet in extract_document(FAB):
            for row in sheet.bom_rows:
                cell = row.cells.get("item_no")
                if cell and cell.value:
                    assert '"' not in cell.value, f"not an item number: {cell.value}"

    def test_duplicate_item_numbers_are_flagged(self):
        from autocheck.models import (BomRow, Cell, Sheet, TemplateFamily,
                                      TextLayer)
        from autocheck.rules.conditions import fab_item_numbers_unique

        def row(v):
            return BomRow(row_no=None, cells={"item_no": Cell(value=v, confidence=1.0)})

        sheet = Sheet(source_path="x.pdf", page_no=0, sheet_type="F",
                      template=TemplateFamily.FAB, text_layer=TextLayer.NATIVE_TEXT,
                      bom_rows=[row("A.0100"), row("A.0101"), row("A.0100")])
        res = fab_item_numbers_unique(
            sheet, None, {"_rule_id": "FAB-ITEM-UNIQUE", "message": "dup {found}"}, None)
        assert len(res.findings) == 1
        assert res.findings[0].found == "A.0100"

    def test_gaps_are_NOT_flagged(self):
        """8601-141F is clean and skips CF.08, CF.11, CG.08, EA2.02, LS.09.
        Flagging gaps would accuse a good drawing - the exact failure this
        release fixes on the MAIN template."""
        from autocheck.models import (BomRow, Cell, Sheet, TemplateFamily,
                                      TextLayer)
        from autocheck.rules.conditions import fab_item_numbers_unique

        def row(v):
            return BomRow(row_no=None, cells={"item_no": Cell(value=v, confidence=1.0)})

        sheet = Sheet(source_path="x.pdf", page_no=0, sheet_type="F",
                      template=TemplateFamily.FAB, text_layer=TextLayer.NATIVE_TEXT,
                      bom_rows=[row("CF.07"), row("CF.09"), row("CF.10"), row("CF.12")])
        res = fab_item_numbers_unique(
            sheet, None, {"_rule_id": "FAB-ITEM-UNIQUE", "message": "x"}, None)
        assert res.findings == []

    def test_assembly_headers_may_repeat(self):
        """Bare group titles ("A", "JB2") are not item numbers."""
        from autocheck.models import (BomRow, Cell, Sheet, TemplateFamily,
                                      TextLayer)
        from autocheck.rules.conditions import fab_item_numbers_unique

        def row(v):
            return BomRow(row_no=None, cells={"item_no": Cell(value=v, confidence=1.0)})

        sheet = Sheet(source_path="x.pdf", page_no=0, sheet_type="F",
                      template=TemplateFamily.FAB, text_layer=TextLayer.NATIVE_TEXT,
                      bom_rows=[row("A"), row("A"), row("JB2")])
        res = fab_item_numbers_unique(
            sheet, None, {"_rule_id": "FAB-ITEM-UNIQUE", "message": "x"}, None)
        assert res.findings == []

    def test_a_fab_pass_is_earned_by_rules_that_actually_ran(self):
        """The lesson from the hollow PASS: count rules that substantively ran,
        not sheets that came back green."""
        from autocheck.extract.document import extract_document
        from autocheck.models import Status
        from autocheck.reference.context import load_job_context
        from autocheck.rules.engine import evaluate_document
        from autocheck.rules.loader import load_rules

        report = evaluate_document(extract_document(FAB),
                                   load_job_context("corpus/job8601.yaml"),
                                   load_rules())
        assert report.is_clean, "141F is clean ground truth"

        substantive = {o.rule_id for p in report.page_reports for o in p.outcomes
                       if o.status is Status.PASS and o.skipped_reason is None}
        for rule_id in ("FAB-JOB-POPULATED", "FAB-DWGNO-POPULATED",
                        "FAB-PAGE-CALLOUT", "FAB-ITEM-UNIQUE",
                        "IC-SHEET-COUNT", "CONTAM-JOB"):
            assert rule_id in substantive, f"{rule_id} did not actually run"

        skipped = {o.rule_id for p in report.page_reports for o in p.outcomes
                   if o.skipped_reason and o.finding is not None}
        assert not skipped, f"checks not performed: {skipped}"


# --------------------------------------------------------------------------- #
# A locked-output rename must not be reported as a stamp problem
# --------------------------------------------------------------------------- #
def test_save_note_and_stamp_warning_are_separate_fields():
    """Both are surfaced as a fixed caption per field, so folding the save note
    into stamp_warning made a renamed file report "STAMP OVERLAPS DRAWING" -
    telling the designer to inspect a stamp that is perfectly fine."""
    from pathlib import Path

    from autocheck.models import Status
    from autocheck.pipeline import FileResult

    f = FileResult(source=Path("a.pdf"), output=Path("a (2).pdf"),
                   status=Status.PASS, b_count=0, review_count=0,
                   save_note="\"a.pdf\" was open in another program")
    assert f.save_note and f.stamp_warning is None
    assert f.label == "CLEAN"


# --------------------------------------------------------------------------- #
# Catalog numbers are not job numbers (raised by independent verification)
# --------------------------------------------------------------------------- #
class TestCatalogNumbersAreNotJobNumbers:
    """The bare-token path keys on the job's leading digit, so for job 8601 any
    8000-8999 token qualifies. Square D / Schneider Class 8501 (relay), 8536
    (contactor) and 8903 (lighting contactor) are everyday designations on
    industrial electrical drawings — exactly what CAPE ELECTRIC would print.
    Context decides: a catalog word before, or a unit after, means it is not a
    job number.
    """

    def _codes(self, text, job="8601"):
        return [c for _k, c, _o in identity_tokens(text, job)]

    @pytest.mark.parametrize("text", [
        "CLASS 8536 CONTACTOR, 3 POLE",
        "TYPE 8501 RELAY, 4 POLE, 120V COIL",
        "CLASS 8903 LIGHTING CONTACTOR 30A",
        "CAT. 8940 STARTER",
        "SERIES 8720 DISCONNECT",
        "NEMA 8500 ENCLOSURE",
        "MODEL 8811",
        "8760 HRS/YR OPERATION",
        "8000 A BUS",
        "8500 LBS",
        "SERVICE ENTRANCE 480V, 3PH, 3W, 8000A BUS",
    ])
    def test_not_flagged(self, text):
        assert self._codes(text) == [], text

    @pytest.mark.parametrize("text", [
        "8600-205-I",
        "CAL8600N071CG,",
        "PROJECT NUMBER: 8600",
        "8600",
        "DISCRETE JOB NUMBERS: 8600",
        "JOB 8600",
    ])
    def test_real_contamination_still_caught(self, text):
        assert self._codes(text) == ["8600"], text

    def test_a_catalog_word_never_excludes_a_drawing_number(self):
        """Strong contexts are unambiguous job positions and are never
        suppressed, however the line reads."""
        assert self._codes("CLASS 8600-205-I") == ["8600"]
        assert self._codes("TYPE CAL8600N071CG") == ["8600"]


def test_the_red_box_lands_on_the_number_not_the_start_of_the_line():
    """Scanning line text (needed for the catalog context) must not cost the
    tight box: the offset is mapped back to the word carrying the code."""
    from autocheck.models import BBox, Sheet, TemplateFamily, TextLayer, TextSpan
    from autocheck.rules.conditions import _identity_scan_units, _OffsetCells

    def span(t, x):
        return TextSpan(text=t, bbox=BBox(x0=x, y0=100, x1=x + 30, y1=110),
                        source="ocr", confidence=0.9)

    sheet = Sheet(source_path="x.pdf", page_no=0, sheet_type="I",
                  template=TemplateFamily.MAIN, text_layer=TextLayer.VECTOR_ONLY,
                  text_spans=[span("DISCRETE", 100), span("JOB", 140),
                              span("8600", 180)])
    units = [u for u in _identity_scan_units(sheet) if isinstance(u[2], _OffsetCells)]
    assert len(units) == 1
    _region, text, locator = units[0]
    assert text == "DISCRETE JOB 8600"
    hits = [(c, o) for _k, c, o in identity_tokens(text, "8601")]
    assert hits and hits[0][0] == "8600"
    cell = locator.at(hits[0][1])
    assert cell.value == "8600"
    assert cell.bbox.x0 == 180, "box landed on the wrong word"


# --------------------------------------------------------------------------- #
# The FAB signature block is not a bill of material
# --------------------------------------------------------------------------- #
def test_the_fab_signature_block_is_not_read_as_bom_rows(tmp_path):
    """From the second production run: 8601-021F page 5 came back NEEDS_REVIEW.
    The page carries no bill of material at all — it is the approval block —
    but the extractor scraped "THE CALVERT COMPANY", "Drawn By: E3" and the
    company address as six BOM rows, which was enough to clear the raw-row-count
    threshold and trip the "item numbers not readable" penalty on a good page.
    """
    from autocheck.extract.bom import _is_fab_footer

    assert _is_fab_footer("THE CALVERT COMPANY")
    assert _is_fab_footer("Drawn By: E3")
    assert _is_fab_footer("Approved By: TWR")
    assert _is_fab_footer("Customer: CAPE ELECTRIC")
    assert _is_fab_footer("End User: VICKSBURG STATION")
    assert _is_fab_footer("QR-4.04.16   Rev. 4(b)")
    # Real BOM rows must NOT be mistaken for the footer.
    assert not _is_fab_footer("1 EA HOUSING A A.0101 SHEET,AL..125,3003,120X61.50")
    assert not _is_fab_footer("1 EA 8576-14101-I A.0100 BUS SECTION 141A-141B")
    assert not _is_fab_footer("1 EA K-2000 A A.0108 GROUND PAD")


def test_a_fab_page_with_no_bom_is_not_penalised(tmp_path):
    """A page of form furniture has nothing to read, so 'item numbers not read'
    is a false alarm. Its title-block and page-callout rules still run."""
    from autocheck.extract.document import extract_document

    sheets = extract_document(FAB)
    last = sheets[-1]
    assert last.bom_rows == [], "the signature block leaked into the BOM"
    assert last.extraction_confidence == 1.0, last.extraction_notes


# --------------------------------------------------------------------------- #
# AutoCheck must not check its own report page
# --------------------------------------------------------------------------- #
class TestOwnReportPageIsNotADrawing:
    """The appended findings summary QUOTES the findings, wrong job numbers and
    all. Re-check a results folder and AutoCheck reads that page as a drawing
    and flags the codes printed in its own report: on 8601-202-I one real error
    became three, two of them phantoms of the first.
    """

    BAD = "corpus/known_bad/8601-202-I REV 1 SHT 1 OF 1.pdf"

    def test_the_summary_page_is_recognised(self):
        from autocheck.extract.document import extract_document
        sheets = extract_document(self.BAD)
        assert len(sheets) == 2, "fixture should carry an appended summary page"
        assert not sheets[0].is_report_page
        assert sheets[1].is_report_page

    def test_the_summary_page_is_not_checked(self):
        from autocheck.extract.document import extract_document
        from autocheck.reference.context import load_job_context
        from autocheck.rules.engine import evaluate_document
        from autocheck.rules.loader import load_rules

        report = evaluate_document(extract_document(self.BAD),
                                   load_job_context("corpus/job8601.yaml"),
                                   load_rules())
        assert len(report.page_reports) == 1, "our own report page was checked"
        assert report.b_count == 1, "the one real error, and only that"

    def test_the_marker_is_what_the_summary_page_actually_prints(self):
        """Guard the guard: if the heading text changes and the marker does not,
        detection silently stops working and the phantoms come back."""
        import fitz

        from autocheck.models import DocumentReport
        from autocheck.report.summary_page import (SUMMARY_MARKER,
                                                   append_summary_page)

        doc = fitz.open()
        doc.new_page(width=792, height=612)
        page = append_summary_page(doc, DocumentReport(source_path="x.pdf"))
        assert SUMMARY_MARKER in page.get_text()
        doc.close()

    def test_a_real_drawing_is_never_mistaken_for_a_report_page(self):
        from autocheck.extract.document import extract_document
        for sheet in extract_document("corpus/known_good/8601-141F REV 1.pdf"):
            assert not sheet.is_report_page


def test_ocr_reads_the_drawing_not_our_own_markup():
    """A red box is drawn exactly on top of the text it flags, so rendering
    annotations into the OCR input hides the very number being checked. Our own
    markup is not part of the drawing and must not be fed back in.

    NOTE ON THE CAUSE — the first version of this docstring blamed the Windows
    CI failure on tesseract failing to read through the highlight. That was
    wrong, and the log said so plainly: the assertion read ``'8602' in ''``.
    OCR had returned NOTHING, because the pytest step had no tesseract on PATH
    at all (see conftest.py). Reading through the box was never the issue.

    The change this test guards is still right on its own terms — re-checking an
    already-marked-up copy has to read the drawing, not the annotations — so the
    test stays. It just does not mean what it originally claimed to mean.
    """
    import fitz

    from autocheck.extract.ocr import ocr_page

    doc = fitz.open("corpus/known_bad/8601-202-I REV 1 SHT 1 OF 1.pdf")
    try:
        page = doc[0]
        boxes = [a for a in (page.annots() or []) if a.type[1] == "Square"]
        assert boxes, "fixture should carry a red box over the flagged text"
        text = " ".join(s.text for s in ocr_page(page))
        assert "8602" in text, "the wrong job number was hidden by its own box"
    finally:
        doc.close()


class TestAMissingOcrEngineIsNotSilence:
    """Windows CI ran the whole suite with NO tesseract on PATH for sixteen
    builds. `choco install` cannot change the PATH of a step already running,
    and the next step inherits the runner process environment rather than the
    registry — so the pytest step never saw it. The build's own self-test passed
    throughout, because the frozen exe carries tesseract inside it.

    The product was fine. Its verification was hollow: `ocr_page` returned an
    empty list, which is indistinguishable from "this page is blank", so every
    OCR-dependent assertion examined nothing.
    """

    def test_a_reachable_engine_is_reported_as_reachable(self):
        from autocheck.extract.ocr import ocr_available
        ok, why = ocr_available()
        assert ok, why
        assert "tesseract" in why.lower()

    def test_an_unreachable_engine_is_detected_not_swallowed(self, monkeypatch):
        import pytesseract
        from autocheck.extract import ocr as ocr_mod
        monkeypatch.setattr(pytesseract.pytesseract, "tesseract_cmd", "no-such-binary")
        ok, why = ocr_mod.ocr_available()
        assert not ok
        assert "not reachable" in why

    def test_a_missing_engine_is_not_reported_as_a_blank_drawing(self, monkeypatch):
        """"OCR produced no tokens" is a statement about the DRAWING. Saying it
        when the engine is missing tells the user the sheet is empty when in
        truth we never looked at it."""
        import fitz
        import pytesseract

        from autocheck.extract.document import extract_sheet
        monkeypatch.setattr(pytesseract.pytesseract, "tesseract_cmd", "no-such-binary")

        path = "corpus/known_bad/8601-205-I REV 1 SHT 1 OF 1.pdf"
        doc = fitz.open(path)
        try:
            sheet = extract_sheet(path, 0, doc[0])
        finally:
            doc.close()

        notes = " ".join(sheet.extraction_notes)
        assert "OCR engine unavailable" in notes, notes
        assert "NOT read" in notes
        # And it must still be unable to pass, exactly as before.
        assert sheet.extraction_confidence <= 0.1

    def test_the_suite_refuses_to_run_without_ocr(self):
        """Guard the guard. A precondition that cannot stop the run is
        decorative — which is precisely how sixteen green builds happened."""
        import subprocess
        import sys
        import textwrap

        script = textwrap.dedent("""
            import sys
            import pytesseract
            pytesseract.pytesseract.tesseract_cmd = 'no-such-binary'
            import pytest
            sys.exit(pytest.main(['-q', '--no-header',
                                  'tests/test_realrun_fixes.py']))
        """)
        r = subprocess.run([sys.executable, "-c", script],
                           capture_output=True, text=True, timeout=300)
        out = r.stdout + r.stderr
        assert r.returncode != 0, out
        assert "OCR is unavailable" in out, out
        assert "no tests ran" in out, out


class TestTheHybridSheetsTitleBlockIsRead:
    """8601-151-A1 from Sam's fourth production run: 4718 characters of real
    native text (a full, legible title block) beside 24421 vector objects.

    The coverage metric correctly calls it vector_only — the BODY is line
    geometry, so the sheet cannot be affirmatively verified. That classification
    is right and must not change. The CONCLUSION drawn from it was wrong: the
    extractor discarded the native text and then reported "Could not locate the
    CUST field" about a field plainly reading CAPE ELECTRIC. Five such notes on
    a legible title block.
    """

    SHEET = "corpus/known_good/8601-151-A1 REV 2 SHT 1 OF 1.pdf"
    _cache = None

    def _report(self):
        # 151-A1 is 2448x1584 with 24421 vector objects, and OCR runs two
        # segmentation passes over it. Extracting once per test made this class
        # alone take minutes; the result is read-only, so compute it once.
        if TestTheHybridSheetsTitleBlockIsRead._cache is None:
            from autocheck.extract.document import extract_document
            from autocheck.reference.context import load_job_context
            from autocheck.rules.engine import evaluate_document
            from autocheck.rules.loader import load_rules
            sheets = extract_document(self.SHEET)
            TestTheHybridSheetsTitleBlockIsRead._cache = (
                sheets,
                evaluate_document(sheets, load_job_context("corpus/job8601.yaml"),
                                  load_rules()))
        return TestTheHybridSheetsTitleBlockIsRead._cache

    def test_it_is_still_classified_vector_only(self):
        """The whole defense rests on this. Reading the title block must not
        talk us out of the verdict."""
        from autocheck.models import TextLayer
        sheets, _ = self._report()
        assert sheets[0].text_layer is TextLayer.VECTOR_ONLY
        assert sheets[0].extraction_confidence <= 0.5

    def test_it_can_never_read_clean(self):
        _sheets, report = self._report()
        assert not report.is_clean, "a geometry-bodied sheet must not pass"
        assert report.b_count == 0, "and it has no real errors to report"

    def test_the_title_block_is_actually_read(self):
        sheets, _ = self._report()
        tb = {k: c.value for k, c in sheets[0].title_block.items()
              if c and (c.value or "").strip()}
        assert len(tb) >= 5, f"title block was discarded: {tb}"
        joined = " ".join(tb.values()).upper()
        assert "CAPE" in joined, tb

    def test_it_no_longer_claims_it_cannot_find_legible_fields(self):
        """The regression itself. Six notes became one."""
        _sheets, report = self._report()
        findings = [o.finding for pr in report.page_reports
                    for o in pr.outcomes if o.finding]
        cannot = [f for f in findings if "Could not locate" in f.message]
        assert not cannot, (
            "AutoCheck says it cannot find fields that are in the text layer: "
            + "; ".join(f.message[:60] for f in cannot))
        assert len(findings) == 1, [f.message[:60] for f in findings]
        assert findings[0].rule_id == "extraction.confidence"

    def test_a_genuinely_unreadable_sheet_still_says_so(self):
        """Guard the other direction: 200-I really has no title block text
        (71 chars, our own stamp). Those notes are honest and must remain."""
        from autocheck.extract.document import extract_document
        from autocheck.reference.context import load_job_context
        from autocheck.rules.engine import evaluate_document
        from autocheck.rules.loader import load_rules
        sheets = extract_document("corpus/known_good/8601-200-I REV 1 SHT 1 OF 1.pdf")
        report = evaluate_document(sheets, load_job_context("corpus/job8601.yaml"),
                                   load_rules())
        msgs = [o.finding.message for pr in report.page_reports
                for o in pr.outcomes if o.finding]
        assert any("Could not locate" in m for m in msgs), (
            "a sheet with no readable title block must still say so")


def test_a_readable_title_block_does_not_switch_off_the_body_scan():
    """On a hybrid export the title block is real text and the body is geometry,
    so a readable title block says NOTHING about the rest of the page. The
    fallback identity scan used to stop the moment the title block could be
    read — which would have traded the 151-A1 noise fix for losing 8601-202-I's
    "MATERIAL # 8602-011,..." in the body."""
    from autocheck.extract.document import extract_document
    from autocheck.reference.context import load_job_context
    from autocheck.rules.engine import evaluate_document
    from autocheck.rules.loader import load_rules

    sheets = extract_document("corpus/known_bad/8601-202-I REV 1 SHT 1 OF 1.pdf")
    report = evaluate_document(sheets, load_job_context("corpus/job8601.yaml"),
                               load_rules())
    assert report.b_count == 1, "the body contamination must still be caught"
    msgs = [o.finding.message for pr in report.page_reports
            for o in pr.outcomes if o.finding]
    assert any("8602" in m for m in msgs), msgs
