"""AutoCheck command-line interface.

    autocheck check <path-or-zip> --initials SS --job job8601.yaml --out ./out
    autocheck rules list
    autocheck rules test
    autocheck verify <corpus>

Extraction and report modules are imported lazily inside the commands so the CLI
still loads (e.g. `rules list`, `verify`) even if a layer is mid-development.
"""

from __future__ import annotations

from pathlib import Path

import typer

app = typer.Typer(add_completion=False, help="Check AutoCAD PDF drawings for BOM/title-block errors.")
rules_app = typer.Typer(help="Inspect and test the rule set.")
app.add_typer(rules_app, name="rules")


@app.command()
def check(
    path: str = typer.Argument(..., help="PDF, directory, or ZIP to check."),
    initials: str = typer.Option(..., "--initials", help="Checker initials for the stamp/filename (e.g. SS)."),
    job: str = typer.Option(None, "--job", help="Per-job YAML (JobContext / whitelist)."),
    out: str = typer.Option("./out", "--out", help="Output directory for annotated copies."),
    flatten: bool = typer.Option(False, "--flatten", help="Flatten annotations for archival copies."),
) -> None:
    """Check drawings and write annotated copies + JSON findings + a run summary."""
    from .ingest.discover import discover_pdfs
    from .extract.document import extract_document
    from .rules.engine import evaluate_document
    from .rules.loader import load_rules
    from .reference.context import load_job_context
    from .report.writer import write_annotated_pdf
    from .report.run_summary import build_run_summary

    ctx = load_job_context(job)
    rules = load_rules()
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)

    pdfs = discover_pdfs(path)
    if not pdfs:
        typer.echo(f"No PDFs found at {path}")
        raise typer.Exit(1)

    reports = []
    ran: set[str] = set()
    skipped: dict[str, str] = {}
    placement_warnings: list[str] = []

    for pdf in pdfs:
        sheets = extract_document(str(pdf))
        report = evaluate_document(sheets, ctx, rules)
        reports.append(report)

        # Which rules actually produced a verdict, and which self-disabled for
        # missing reference data. Derived from real outcomes, not from the rule
        # list, so the summary can never claim a skipped rule was run.
        for page in report.page_reports:
            for o in page.outcomes:
                if o.skipped_reason and o.finding is None:
                    skipped[o.rule_id] = o.skipped_reason
                else:
                    ran.add(o.rule_id)

        # write_annotated_pdf writes the findings JSON alongside the PDF itself.
        out_pdf = write_annotated_pdf(str(pdf), report, out_dir, initials, flatten=flatten)

        # Surface a stamp that could not be placed clear of drawing content.
        placement = getattr(write_annotated_pdf, "last_placement", None)
        if placement is not None and getattr(placement, "fallback", False):
            warn = (f"{Path(out_pdf).name}: stamp could not be placed clear of "
                    f"existing content (residual={getattr(placement, 'verify_residual', '?')} "
                    f"dark px) — CHECK STAMP PLACEMENT BY HAND.")
            placement_warnings.append(warn)
            typer.echo(f"  !! {warn}")

        status = report.document_status.value
        typer.echo(f"[{status}] {Path(pdf).name} -> {Path(out_pdf).name} "
                   f"(B={report.b_count}, review={report.review_count})")

    ran -= set(skipped)
    summary = build_run_summary(reports, sorted(ran),
                                [f"{rid} ({why})" for rid, why in sorted(skipped.items())])
    if placement_warnings:
        summary += ("\n\nSTAMP PLACEMENT WARNINGS:\n"
                    + "\n".join(f"  !! {w}" for w in placement_warnings) + "\n")

    # Unique per run so a second invocation cannot silently overwrite the first.
    from datetime import datetime
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    (out_dir / f"run_summary_{stamp}.txt").write_text(summary)
    typer.echo("\n" + summary)


@rules_app.command("list")
def rules_list() -> None:
    """List every loaded rule."""
    from .rules.loader import load_rules
    for r in load_rules():
        typer.echo(f"{r.id:22} [{r.rule_class:9}] {r.check:22} {r.title}")


@rules_app.command("test")
def rules_test() -> None:
    """Validate that all rule configs load and reference known checks."""
    from .rules.loader import load_rules
    from .rules.conditions import PRIMITIVES
    try:
        rules = load_rules()
    except Exception as e:  # noqa: BLE001
        typer.echo(f"RULE CONFIG ERROR: {e}")
        raise typer.Exit(1)
    typer.echo(f"OK — {len(rules)} rules loaded, all checks valid.")
    typer.echo(f"Available checks: {', '.join(sorted(PRIMITIVES))}")


@app.command()
def verify(
    corpus: str = typer.Argument("corpus", help="Corpus directory."),
    job: str = typer.Option(None, "--job", help="Per-job YAML; defaults to <corpus>/job8601.yaml."),
) -> None:
    """Run the corpus regression and report recall / false positives / regressions."""
    from .verify import verify_corpus, format_report, load_last_run, save_last_run
    last = load_last_run(corpus)
    results = verify_corpus(corpus, job)
    typer.echo(format_report(results, last))
    save_last_run(results, corpus)
    if not all(r.ok for r in results):
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
