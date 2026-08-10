"""One shared run pipeline for every front end.

The CLI and the GUI both call ``run_check`` so they can never drift apart: a fix
to the checking flow lands in both at once. Front ends supply a ``progress``
callback and render the returned ``RunResult`` however they like.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from .models import DocumentReport, JobContext, Status


@dataclass
class FileResult:
    """What happened to one input PDF."""

    source: Path
    output: Path | None
    status: Status
    b_count: int
    review_count: int
    stamp_warning: str | None = None
    # Set when the intended output name was locked (open in a viewer) and the
    # copy went to "... (2).pdf". Kept SEPARATE from stamp_warning: the two mean
    # completely different things and the window prints a fixed caption per
    # field, so folding them together made a renamed file report
    # "STAMP OVERLAPS DRAWING".
    save_note: str | None = None
    error: str | None = None

    @property
    def label(self) -> str:
        """Plain-language verdict for a shop floor reader."""
        if self.error:
            return "ERROR"
        return {
            Status.PASS: "CLEAN",
            Status.FAIL: "ERRORS FOUND",
            Status.NEEDS_REVIEW: "NEEDS REVIEW",
        }[self.status]


@dataclass
class RunResult:
    files: list[FileResult] = field(default_factory=list)
    summary: str = ""
    summary_path: Path | None = None
    out_dir: Path | None = None

    @property
    def n_clean(self) -> int:
        return sum(1 for f in self.files if not f.error and f.status is Status.PASS)

    @property
    def n_failed(self) -> int:
        return sum(1 for f in self.files if not f.error and f.status is Status.FAIL)

    @property
    def n_review(self) -> int:
        return sum(1 for f in self.files if not f.error and f.status is Status.NEEDS_REVIEW)

    @property
    def n_errors(self) -> int:
        return sum(1 for f in self.files if f.error)



def _unit(rule_id: str, rules, n: int) -> str:
    """"sheets" or "documents", whichever the rule actually counted."""
    doc_scoped = any(r.id == rule_id and r.is_document_scoped for r in rules)
    word = "document" if doc_scoped else "sheet"
    return word if n == 1 else word + "s"

def run_check(
    path: str | Path,
    initials: str,
    job: "str | Path | JobContext | None",
    out_dir: str | Path,
    flatten: bool = False,
    progress: Callable[[int, int, str], None] | None = None,
) -> RunResult:
    """Discover, extract, evaluate and annotate every PDF under ``path``.

    ``job`` may be a path to a job YAML **or** an already-built ``JobContext``,
    so a front end can collect the job details itself and never require a file on
    disk. ``progress(done, total, filename)`` is called before each file so a
    front end can drive a progress bar. Raises ValueError if initials are missing
    — there is no default checker, by decision.
    """
    from .ingest.discover import discover_pdfs
    from .extract.document import extract_document
    from .rules.engine import evaluate_document
    from .rules.loader import load_rules
    from .reference.context import load_job_context
    from .report.writer import write_annotated_pdf
    from .report.run_summary import build_run_summary

    initials = (initials or "").strip()
    if not initials:
        raise ValueError("Checker initials are required — there is no default.")

    ctx = job if isinstance(job, JobContext) else load_job_context(str(job) if job else None)
    rules = load_rules()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    pdfs = discover_pdfs(str(path))
    result = RunResult(out_dir=out_dir)
    if not pdfs:
        result.summary = f"No PDF drawings found at {path}"
        return result

    reports: list[DocumentReport] = []
    ran: set[str] = set()
    skipped: dict[str, str] = {}
    # Per-rule SHEET COUNTS. A whole-job run skips almost every rule somewhere
    # (one unreadable sheet is enough), and the old code subtracted any such rule
    # from "Rules run" entirely — so CONTAM-JOB, which caught three real
    # drawings, was reported only under "checks NOT PERFORMED". That reads as
    # "contamination was not checked", which is the opposite of the truth.
    ran_sheets: dict[str, int] = {}
    skipped_sheets: dict[str, int] = {}
    # Rules that PASSED without inspecting anything. Tracked separately because
    # counting them as "ran" is how a hollow pass hides: IC-BOM-ITEM-SEQ
    # reported PASS on six FAB pages having examined zero rows, and the summary
    # listed it under "Rules run".
    examined_any: set[str] = set()
    vacuous: set[str] = set()
    placement_warnings: list[str] = []
    save_notes: list[str] = []

    for i, pdf in enumerate(pdfs):
        if progress:
            progress(i, len(pdfs), Path(pdf).name)
        try:
            sheets = extract_document(str(pdf))
            report = evaluate_document(sheets, ctx, rules)
            reports.append(report)

            for page in report.page_reports:
                for o in page.outcomes:
                    if o.skipped_reason and o.finding is None:
                        skipped[o.rule_id] = o.skipped_reason
                        skipped_sheets[o.rule_id] = skipped_sheets.get(o.rule_id, 0) + 1
                    elif o.examined == 0:
                        vacuous.add(o.rule_id)
                    else:
                        if o.examined:
                            examined_any.add(o.rule_id)
                        ran.add(o.rule_id)
                        ran_sheets[o.rule_id] = ran_sheets.get(o.rule_id, 0) + 1

            out_pdf = write_annotated_pdf(str(pdf), report, out_dir, initials,
                                          flatten=flatten)

            warn = None
            placement = getattr(write_annotated_pdf, "last_placement", None)
            if placement is not None and getattr(placement, "fallback", False):
                warn = (f"stamp could not be placed clear of existing content "
                        f"(residual={getattr(placement, 'verify_residual', '?')} dark px) "
                        f"- CHECK STAMP PLACEMENT BY HAND")
                placement_warnings.append(f"{Path(out_pdf).name}: {warn}")

            # The previous copy was open in a viewer, so this one was written
            # under a different name. The drawing WAS checked - say where it went
            # rather than letting the reader think the name is a mistake.
            save_note = getattr(write_annotated_pdf, "last_save_note", None)
            if save_note:
                save_notes.append(save_note)

            result.files.append(FileResult(
                source=Path(pdf), output=Path(out_pdf),
                status=report.document_status,
                b_count=report.b_count, review_count=report.review_count,
                stamp_warning=warn, save_note=save_note,
            ))
        except Exception as e:  # one bad drawing must not sink the batch
            result.files.append(FileResult(
                source=Path(pdf), output=None, status=Status.NEEDS_REVIEW,
                b_count=0, review_count=0, error=f"{type(e).__name__}: {e}",
            ))

    if progress:
        progress(len(pdfs), len(pdfs), "")

    # A rule that examined nothing EVERYWHERE it applied never really ran.
    vacuous_only = sorted((vacuous - examined_any) - set(ran))
    ran -= set(vacuous_only)
    summary = build_run_summary(
        reports,
        # A document-scoped rule records ONE outcome per document, so calling
        # its count "sheets" overstates what it looked at — FAB-CUSTOMER-MATCHES
        # reads 14 documents, not 14 of the 77 fab sheets. This summary exists
        # to make coverage honest; the unit has to be honest too.
        [f"{rid} (on {ran_sheets[rid]} {_unit(rid, rules, ran_sheets[rid])})"
         for rid in sorted(ran)],
        [f"{rid} on {skipped_sheets[rid]} sheet"
         f"{'s' if skipped_sheets[rid] != 1 else ''} ({why})"
         for rid, why in sorted(skipped.items())])
    if vacuous_only:
        summary += ("\n\nRules that had NOTHING TO EXAMINE on these drawings:\n"
                    + "\n".join(f"  ~ {rid}" for rid in vacuous_only)
                    + "\n  (they passed without inspecting anything - do not read"
                      " them as coverage)\n")
    if placement_warnings:
        summary += ("\n\nSTAMP PLACEMENT WARNINGS:\n"
                    + "\n".join(f"  !! {w}" for w in placement_warnings) + "\n")
    if save_notes:
        summary += ("\n\nSAVED UNDER A DIFFERENT NAME (old copy was open):\n"
                    + "\n".join(f"  !! {n}" for n in save_notes) + "\n")
    errored = [f for f in result.files if f.error]
    if errored:
        summary += ("\n\nFILES THAT COULD NOT BE PROCESSED:\n"
                    + "\n".join(f"  !! {f.source.name}: {f.error}" for f in errored) + "\n")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    summary_path = out_dir / f"run_summary_{stamp}.txt"
    # Explicit encoding: finding messages reach this text, and writing an em dash
    # with the Windows locale default raises UnicodeEncodeError - which would lose
    # the whole run summary at the very last step.
    summary_path.write_text(summary, encoding="utf-8")

    result.summary = summary
    result.summary_path = summary_path
    return result
