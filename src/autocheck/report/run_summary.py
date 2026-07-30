"""Human-readable run summary.

Its whole job is to make a partial check impossible to mistake for a complete
one: it states which rules ran, which were skipped for missing reference data,
and which sheets came out NEEDS_REVIEW (unchecked / not verified clean).
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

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

    lines.append(f"Rules SKIPPED for missing reference data ({len(rules_skipped)}):")
    if rules_skipped:
        for r in rules_skipped:
            lines.append(f"  ! {r}   -> affected sheets are NOT fully verified")
    else:
        lines.append("  (none - all applicable rules had the data they needed)")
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

    if n_review or rules_skipped:
        lines.append("WARNING: this run is a PARTIAL check. Sheets marked "
                     "NEEDS_REVIEW and rules skipped above were not verified "
                     "clean. Do not treat this as a complete pass.")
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
