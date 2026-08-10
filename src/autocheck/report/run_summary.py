"""Human-readable run summary.

Its whole job is to make a partial check impossible to mistake for a complete
one: it states which rules ran, which were skipped for missing reference data,
and which sheets came out NEEDS_REVIEW (unchecked / not verified clean).
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from ..ingest.classify import is_familiar_sheet_type
from ..models import DocumentReport, Status


def build_run_summary(reports: list[DocumentReport],
                      rules_ran: Iterable[str],
                      rules_skipped: Iterable[str]) -> str:
    """Return a plain-text summary of a run over ``reports``."""
    rules_ran = list(rules_ran)
    rules_skipped = list(rules_skipped)

    lines: list[str] = []
    lines.append("=" * 64)
    lines.append("AutoCheck run summary")
    lines.append("=" * 64)

    n_docs = len(reports)
    n_clean = sum(1 for r in reports if r.is_clean)
    n_fail = sum(1 for r in reports if r.document_status is Status.FAIL)
    n_review = sum(1 for r in reports if r.document_status is Status.NEEDS_REVIEW)
    lines.append(f"Documents checked : {n_docs}")
    lines.append(f"  clean (PASS)    : {n_clean}")
    lines.append(f"  FAIL            : {n_fail}")
    lines.append(f"  NEEDS_REVIEW    : {n_review}")
    lines.append("")

    lines.append(f"Rules run ({len(rules_ran)}):")
    if rules_ran:
        for r in rules_ran:
            lines.append(f"  + {r}")
    else:
        lines.append("  (none)")
    lines.append("")

    # Two different kinds of "skipped", and conflating them is what makes a
    # warning banner meaningless. Extrinsic checks having no data source is a
    # standing, known v1.0 condition present on EVERY run; a check that could not
    # run on THIS sheet (unreadable page, missing job context) is a real alarm.
    extrinsic_skips = [r for r in rules_skipped if "missing reference data" in r]
    blocking_skips = [r for r in rules_skipped if "missing reference data" not in r]

    lines.append(f"Checks NOT PERFORMED on these sheets ({len(blocking_skips)}):")
    if blocking_skips:
        for r in blocking_skips:
            lines.append(f"  ! {r}   -> affected sheets are NOT fully verified")
    else:
        lines.append("  (none - every applicable check ran)")
    lines.append("")

    lines.append(f"Extrinsic checks unavailable in v1.0 - no data source ({len(extrinsic_skips)}):")
    if extrinsic_skips:
        for r in extrinsic_skips:
            lines.append(f"  - {r}")
        lines.append("  (expected: these compare against external sources that are "
                     "not wired up yet)")
    else:
        lines.append("  (none)")
    lines.append("")

    # Unchecked / not-clean sheets: any page that is not an affirmative PASS.
    lines.append("Sheets NOT verified clean (NEEDS_REVIEW / FAIL pages):")
    any_flagged = False
    for r in reports:
        for p in r.page_reports:
            st = p.page_status
            if st is Status.PASS:
                continue
            any_flagged = True
            tag = "UNCHECKED" if st is Status.NEEDS_REVIEW else "FAILED"
            lines.append(
                f"  [{tag}] {Path(r.source_path).name}  page {p.page_no + 1}"
                f"  ({p.sheet_type}, {p.text_layer.value})"
            )
    if not any_flagged:
        lines.append("  (none - every sheet affirmatively passed every check)")
    lines.append("")

    # Sheet types nobody has looked at before. These ARE checked like any other
    # drawing (an F is a bill of material, everything else is a drawing), so
    # this is not a warning — it is a heads-up that the job contains a kind of
    # sheet the tool has not been shown before. Sam's drawings vary by internal
    # vs customer print, sheet size and content, so a new type is worth a look
    # even when it came back clean. Silent when there are none, because a
    # section that always prints is one nobody reads.
    unfamiliar: dict[str, int] = {}
    for r in reports:
        for p in r.page_reports:
            if p.sheet_type and p.sheet_type != "UNKNOWN" \
                    and not is_familiar_sheet_type(p.sheet_type):
                unfamiliar[p.sheet_type] = unfamiliar.get(p.sheet_type, 0) + 1
    if unfamiliar:
        lines.append(f"Sheet types not seen before ({len(unfamiliar)}):")
        for st, n in sorted(unfamiliar.items()):
            lines.append(f"  ? {st} (on {n} sheet{'s' if n != 1 else ''})")
        lines.append("  (these were checked as drawings - worth confirming that "
                     "is right for this type)")
        lines.append("")

    # The loud banner fires only for a genuinely partial check — an unverified
    # sheet or a check that could not run — NOT for the standing absence of
    # extrinsic data sources, which is true of every v1.0 run and would train
    # readers to ignore the warning.
    if n_review or n_fail or blocking_skips:
        lines.append("WARNING: this run is a PARTIAL check. Sheets marked "
                     "NEEDS_REVIEW and checks not performed above were not "
                     "verified clean. Do not treat this as a complete pass.")
        lines.append("")

    lines.append("=" * 64)
    return "\n".join(lines)


def write_run_summary(reports: list[DocumentReport],
                      rules_ran: Iterable[str],
                      rules_skipped: Iterable[str],
                      path) -> Path:
    """Write the run summary to ``path``. Returns the Path."""
    path = Path(path)
    text = build_run_summary(reports, rules_ran, rules_skipped)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
