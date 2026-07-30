"""Pipeline tests — the shared code path behind both the CLI and the GUI."""

import pytest

from autocheck.pipeline import run_check


def test_initials_are_required(tmp_path):
    """There is no default checker, by decision."""
    for bad in ("", "   ", None):
        with pytest.raises(ValueError):
            run_check("corpus/known_good", bad, "corpus/job8601.yaml", tmp_path)


def test_one_bad_pdf_does_not_sink_the_batch(tmp_path):
    """A corrupt drawing is reported and the rest still get checked."""
    src = tmp_path / "in"
    src.mkdir()
    import shutil
    shutil.copy("corpus/known_good/8601-131-A5 REV 2 SHT 1 OF 1.pdf", src / "good.pdf")
    (src / "broken.pdf").write_bytes(b"%PDF-1.4 this is not a real pdf")

    result = run_check(src, "SS", "corpus/job8601.yaml", tmp_path / "out")
    assert len(result.files) == 2
    assert result.n_errors == 1
    assert any(f.error is None and f.output is not None for f in result.files)


def test_no_job_file_never_produces_a_clean_pass(tmp_path):
    """Missing reference data must route to NEEDS_REVIEW, never PASS."""
    result = run_check("corpus/known_good", "SS", None, tmp_path / "out")
    assert result.n_clean == 0
    assert result.n_review == len(result.files)


def test_stamp_collision_is_reported(tmp_path):
    """REGRESSION: a stamp that could not be placed clear of drawing content was
    computed and then discarded, so a sheet could ship with the stamp printed
    over the drawing and nothing said so. 141F is the known collision case."""
    result = run_check("corpus/known_good/8601-141F REV 1.pdf", "SS",
                       "corpus/job8601.yaml", tmp_path / "out")
    assert len(result.files) == 1
    assert result.files[0].stamp_warning, "stamp collision must be surfaced"
