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
    from .pipeline import run_check

    try:
        result = run_check(path, initials, job, out, flatten=flatten)
    except ValueError as e:
        typer.echo(str(e))
        raise typer.Exit(1)

    if not result.files:
        typer.echo(result.summary or f"No PDFs found at {path}")
        raise typer.Exit(1)

    for f in result.files:
        if f.error:
            typer.echo(f"[ERROR] {f.source.name}: {f.error}")
            continue
        if f.stamp_warning:
            typer.echo(f"  !! {f.output.name}: {f.stamp_warning}")
        if f.save_note:
            typer.echo(f"  !! {f.save_note}")
        typer.echo(f"[{f.status.value}] {f.source.name} -> {f.output.name} "
                   f"(B={f.b_count}, review={f.review_count})")

    typer.echo("\n" + result.summary)


@app.command()
def gui() -> None:
    """Open the AutoCheck desktop window."""
    try:
        from .gui import main as gui_main
    except ImportError as e:  # tkinter missing from this Python build
        typer.echo(
            "The desktop UI needs Tkinter, which is missing from this Python "
            f"installation ({e}).\n"
            "On Windows, reinstall Python from python.org with the default "
            "options (Tkinter is included).\n"
            "On Linux, install the system package: apt-get install python3-tk"
        )
        raise typer.Exit(1)
    gui_main()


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
