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
    data = yaml.safe_load(p.read_text()) or {}
    if not isinstance(data, dict):
        raise ValueError(f"Job context YAML must be a mapping, got {type(data).__name__}")
    # Only pass through recognized fields; ignore comments/extras gracefully.
    allowed = set(JobContext.model_fields.keys())
    clean = {k: v for k, v in data.items() if k in allowed}
    return JobContext(**clean)


def default_drawing_number_pattern(job_number: str) -> str:
    """Derive the drawing-number regex from the job number when the YAML omits it.

    Pattern (per CLAUDE.md): [JOB#]-XXX-Y[Y[Y]] = job prefix, 3-digit run, and a
    1-3 char alphanumeric type suffix (optionally hyphen-separated).
    """
    return rf"^{job_number}-\d{{3}}-?[A-Z0-9]{{1,3}}$"
