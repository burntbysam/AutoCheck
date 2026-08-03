"""Load a JobContext (the per-job whitelist / external source of truth).

For v1.0 the only real provider is the manual YAML provider. The file provider
(CSV/Excel) is a stub behind the same interface so extrinsic checks can plug in
later without a rewrite (see providers.py).
"""

from __future__ import annotations

from pathlib import Path

import yaml

from ..models import JobContext


def load_job_context(path: str | Path | None) -> JobContext:
    """Load a JobContext from a YAML file. ``None`` -> an empty context.

    An empty / partial context is valid: extrinsic rules self-disable to
    NEEDS_REVIEW (never PASS) for whatever fields are absent.
    """
    if path is None:
        return JobContext()
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Job context file not found: {p}")
    # Explicit encoding: a job file may carry a customer name with an accent or a
    # typographic dash, and the locale default is cp1252 on Windows.
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Job context YAML must be a mapping, got {type(data).__name__}")
    # Only pass through recognized fields; ignore comments/extras gracefully.
    allowed = set(JobContext.model_fields.keys())
    clean = {k: v for k, v in data.items() if k in allowed}
    return JobContext(**clean)


def save_job_context(ctx: JobContext, path: str | Path) -> Path:
    """Write a JobContext back out as a job YAML.

    Lets someone build the job details once in the app and hand the file to the
    next person, without the app ever *requiring* a file to run.
    """
    p = Path(path)
    if p.suffix.lower() not in (".yaml", ".yml"):
        p = p.with_suffix(".yaml")
    data = {
        "job_number": ctx.job_number,
        "customer": ctx.customer,
        "project_name": ctx.project_name,
        "customer_po": ctx.customer_po,
        "current_revision": ctx.current_revision,
        "drawing_number_pattern": ctx.drawing_number_pattern,
        "discrete_job_numbers": ctx.discrete_job_numbers or [],
    }
    data = {k: v for k, v in data.items() if v not in (None, "", [])}
    header = (
        "# AutoCheck job file.\n"
        "# The details a drawing is checked against. Edit in Notepad or in the\n"
        "# AutoCheck window, and save a copy per job.\n"
    )
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(header + yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return p


def default_drawing_number_pattern(job_number: str) -> str:
    """Derive the drawing-number regex from the job number when the YAML omits it.

    Pattern (per CLAUDE.md): [JOB#]-XXX-Y[Y[Y]] = job prefix, 3-digit run, and a
    1-3 char alphanumeric type suffix (optionally hyphen-separated).
    """
    return rf"^{job_number}-\d{{3}}-?[A-Z0-9]{{1,3}}$"
