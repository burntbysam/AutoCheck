"""Corpus regression: run the pipeline over corpus/ and diff against expected/.

This is the verifier agent's primary instrument and backs `autocheck verify`.
Reports recall (expected findings hit), false positives (unexpected FAILs), and
regressions vs the last run (stored in corpus/.last_run.json).

Extraction is imported lazily so this module loads even before the extract layer
is complete.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .models import DocumentReport, Status, TemplateFamily, TextLayer
from .reference.context import load_job_context
from .rules.engine import evaluate_document
from .rules.loader import load_rules


@dataclass
class DrawingResult:
    name: str
    ok: bool
    expected_clean: bool
    actual_clean: bool
    expected_b: int
    actual_b: int
    recall_hits: int
    recall_total: int
    false_positives: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    error: str | None = None


def vector_trap_violations(report: DocumentReport) -> list[str]:
    """Pages that read as PASS despite being unreadable. Must always be empty.

    STRUCTURAL INVARIANT, asserted independently of expected/*.json. Independent
    verification pointed out that this harness only diffed findings against the
    expectation files — so it could not have caught a regression that let an
    unreadable sheet read clean, the single most dangerous failure in the
    project. An expectation file is data and can itself be wrong; this is
    derived from the report.
    """
    out = [
        f"page {pr.page_no + 1} is {pr.text_layer.value} but PASSED"
        for pr in report.page_reports
        if pr.text_layer is not TextLayer.NATIVE_TEXT
        and pr.page_status is Status.PASS
    ]
    out += [
        f"page {pr.page_no + 1} template UNKNOWN but PASSED"
        for pr in report.page_reports
        if pr.template is TemplateFamily.UNKNOWN
        and pr.page_status is Status.PASS
    ]
    return out


def _run_pipeline(pdf_path: Path, ctx) -> DocumentReport:
    from .extract.document import extract_document  # lazy: extract layer may be WIP
    sheets = extract_document(str(pdf_path))
    return evaluate_document(sheets, ctx, load_rules())


def _match_expected(expected_finding: dict, actual: list) -> bool:
    """An expected finding is satisfied if some actual finding shares its rule_id
    and (when given) its 'found' value and status."""
    rid = expected_finding.get("rule_id")
    found = expected_finding.get("found")
    want_status = expected_finding.get("status", "FAIL")
    for f in actual:
        if f.rule_id != rid:
            continue
        if found is not None and (f.found or "") != str(found):
            continue
        if f.status.value != want_status:
            continue
        return True
    return False


def verify_corpus(corpus_dir: str | Path = "corpus", job: str | None = None) -> list[DrawingResult]:
    corpus = Path(corpus_dir)
    expected_dir = corpus / "expected"
    job_yaml = job or (corpus / "job8601.yaml")
    ctx = load_job_context(job_yaml)

    pdfs = {p.name: p for sub in ("known_good", "known_bad")
            for p in (corpus / sub).glob("*.pdf")}

    results: list[DrawingResult] = []
    for exp_file in sorted(expected_dir.glob("*.json")):
        exp = json.loads(exp_file.read_text(encoding="utf-8"))
        src = exp["source"]
        pdf = pdfs.get(src)
        if pdf is None:
            results.append(DrawingResult(src, False, exp.get("is_clean", True), False,
                                         exp.get("b_count", 0), 0, 0, 0,
                                         error=f"PDF not found in corpus: {src}"))
            continue
        try:
            report = _run_pipeline(pdf, ctx)
        except Exception as e:  # extraction not ready / crashed
            results.append(DrawingResult(src, False, exp.get("is_clean", True), False,
                                         exp.get("b_count", 0), 0, 0,
                                         len(exp.get("expected_findings", [])),
                                         error=f"{type(e).__name__}: {e}"))
            continue

        actual = report.all_findings
        actual_fail = [f for f in actual if f.status is Status.FAIL]

        exp_findings = exp.get("expected_findings", [])
        # Expand any expected finding with a 'count' into that many expectations.
        expanded = []
        for ef in exp_findings:
            expanded.extend([ef] * int(ef.get("count", 1)))
        hits = sum(1 for ef in exp_findings if _match_expected(ef, actual))
        missed = [f"{ef.get('rule_id')}:{ef.get('found')}" for ef in exp_findings
                  if not _match_expected(ef, actual)]

        expected_rules = {ef.get("rule_id") for ef in exp_findings}
        fps = [f"{f.rule_id}:{f.found}" for f in actual_fail if f.rule_id not in expected_rules]

        actual_clean = report.is_clean
        actual_b = report.b_count

        trap_violations = vector_trap_violations(report)

        ok = (
            not trap_violations
            and
            actual_clean == exp.get("is_clean", True)
            and actual_b == exp.get("b_count", 0)
            and not missed
            and not fps
        )
        results.append(DrawingResult(
            name=src, ok=ok,
            expected_clean=exp.get("is_clean", True), actual_clean=actual_clean,
            expected_b=exp.get("b_count", 0), actual_b=actual_b,
            recall_hits=hits, recall_total=len(exp_findings),
            false_positives=fps, missed=missed,
            error=("VECTOR TRAP: " + "; ".join(trap_violations)
                   if trap_violations else None),
        ))
    return results


def format_report(results: list[DrawingResult], last: dict | None = None) -> str:
    lines = ["AutoCheck corpus verification", "=" * 60]
    total_hits = sum(r.recall_hits for r in results)
    total_expected = sum(r.recall_total for r in results)
    total_fp = sum(len(r.false_positives) for r in results)
    passed = sum(1 for r in results if r.ok)
    for r in results:
        status = "OK " if r.ok else "XX "
        line = (f"{status}{r.name}\n"
                f"     clean exp={r.expected_clean} act={r.actual_clean} | "
                f"B exp={r.expected_b} act={r.actual_b} | "
                f"recall {r.recall_hits}/{r.recall_total}")
        if r.error:
            line += f"\n     ERROR: {r.error}"
        if r.missed:
            line += f"\n     MISSED: {', '.join(r.missed)}"
        if r.false_positives:
            line += f"\n     FALSE POSITIVES: {', '.join(r.false_positives)}"
        # Regression vs last run
        if last and r.name in last:
            if last[r.name] and not r.ok:
                line += "\n     !! REGRESSION vs last run (was OK, now failing)"
        lines.append(line)
    lines.append("=" * 60)
    lines.append(f"Drawings passing: {passed}/{len(results)} | "
                 f"recall {total_hits}/{total_expected} | false positives {total_fp}")
    return "\n".join(lines)


def load_last_run(corpus_dir: str | Path = "corpus") -> dict | None:
    p = Path(corpus_dir) / ".last_run.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return None


def save_last_run(results: list[DrawingResult], corpus_dir: str | Path = "corpus") -> None:
    p = Path(corpus_dir) / ".last_run.json"
    p.write_text(json.dumps({r.name: r.ok for r in results}, indent=2), encoding="utf-8")
