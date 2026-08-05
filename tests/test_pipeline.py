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
    over the drawing and nothing said so.

    This used to use 141F as the collision case. 141F no longer collides (the
    search now relaxes its preferred edge margin rather than stamping through
    the drawing), so the case is built explicitly: a page with no free space at
    all. Keeping the guard on a drawing that stopped colliding would have
    quietly turned it into a test of nothing.
    """
    import fitz

    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.draw_rect(page.rect, color=(0, 0, 0), fill=(0, 0, 0))
    src = tmp_path / "solid.pdf"
    doc.save(str(src))
    doc.close()

    result = run_check(src, "SS", "corpus/job8601.yaml", tmp_path / "out")
    assert len(result.files) == 1
    assert result.files[0].stamp_warning, "stamp collision must be surfaced"


def test_a_clear_spot_near_the_edge_beats_stamping_over_the_drawing(tmp_path):
    """8601-141F has 3410 collision-free footprints; the roomiest sits 13pt from
    the page edge and the preferred margin was 15, so every one was rejected and
    the stamp went down through "*CAL8601N141*". The margin is a preference;
    "place only where it fits" is not."""
    result = run_check("corpus/known_good/8601-141F REV 1.pdf", "SS",
                       "corpus/job8601.yaml", tmp_path / "out")
    assert len(result.files) == 1
    assert not result.files[0].stamp_warning, (
        "141F has clear space available - the stamp must not overlap content")


def test_launcher_selftest_verifies_the_build():
    """The packaging entry point must verify a build before it is trusted.

    Runs the same self-test the installer and CI run, from source. If this
    breaks, the frozen build's only safety check has broken with it.
    """
    import subprocess, sys, pathlib
    launcher = pathlib.Path("installer/launcher.py").resolve()
    r = subprocess.run([sys.executable, str(launcher), "--selftest",
                        "corpus/known_good", "corpus/job8601.yaml"],
                       capture_output=True, text=True, timeout=300)
    out = r.stdout + r.stderr

    # The rule set must actually load — a build without it would call every
    # drawing clean, which is the failure this self-test exists to catch.
    # The count is derived, not hardcoded: a literal drifts every time a rule is
    # added (it broke when the four FAB rules landed) and the temptation is then
    # to "fix" the guard rather than look at it.
    from autocheck.rules.loader import load_rules
    n_rules = len(load_rules())
    assert n_rules >= 10, f"suspiciously few rules: {n_rules}"
    assert f"rules            : {n_rules}" in out, out
    assert "PDF engine       : PyMuPDF" in out, out
    # It must have really checked the drawings, not just imported libraries.
    assert "end-to-end check" in out, out
    assert "8601-131-A5" in out, out

    if "Tkinter unavailable" in out:
        # Some Python builds ship without Tk (this dev container is one). The
        # frozen build bundles it, and the self-test is right to call it fatal
        # for a windowed app — so only the Tk verdict is skipped here.
        pytest.skip("this interpreter has no Tkinter; Tk verdict not assertable")

    assert "RESULT: OK" in out, out
    assert r.returncode == 0


def test_selftest_survives_a_windowed_build_with_no_stdout(tmp_path):
    """REGRESSION: the packaged app is a GUI-subsystem binary, so sys.stdout is
    None. The first print() in the self-test raised, and it exited non-zero
    having produced no output at all — CI saw a failure it could not explain."""
    import subprocess, sys, textwrap
    script = tmp_path / "windowed.py"
    script.write_text(textwrap.dedent("""
        import sys, runpy
        sys.argv = ['launcher', '--selftest', 'corpus/known_good',
                    'corpus/job8601.yaml']
        sys.stdout = None   # exactly what a windowed exe starts with
        sys.stderr = None
        code = 0
        try:
            runpy.run_path('installer/launcher.py', run_name='__main__')
        except SystemExit as e:
            code = e.code
        sys.stdout = sys.__stdout__
        print('SELFTEST_EXIT', code)
    """))
    r = subprocess.run([sys.executable, str(script)], capture_output=True,
                       text=True, timeout=300)
    # It must complete and report an exit code, not crash on the missing stream.
    assert "SELFTEST_EXIT" in r.stdout, r.stdout + r.stderr
    assert "NoneType" not in r.stderr, r.stderr

    # And the report must still reach disk, since console output can be lost.
    import tempfile, pathlib
    report = pathlib.Path(tempfile.gettempdir()) / "AutoCheck-selftest.txt"
    assert report.exists()
    from autocheck.rules.loader import load_rules
    assert f"rules            : {len(load_rules())}" in report.read_text()


def test_runs_from_a_jobcontext_with_no_file_on_disk(tmp_path):
    """The shipped product is ONE executable: it must check drawings with no job
    YAML anywhere, using details typed into the window."""
    from autocheck.models import JobContext
    from autocheck.reference.context import default_drawing_number_pattern
    ctx = JobContext(job_number="8601", customer="CAPE ELECTRIC",
                     drawing_number_pattern=default_drawing_number_pattern("8601"))
    result = run_check("corpus/known_good", "SS", ctx, tmp_path / "out")
    # Counts are derived from the corpus, not hardcoded: a literal breaks every
    # time a fixture is added and the temptation is then to "fix" the number
    # rather than look at what changed.
    from pathlib import Path
    expected_files = len(list(Path("corpus/known_good").glob("*.pdf")))
    assert len(result.files) == expected_files

    # Three native-text drawings are genuinely clean (141F earns its PASS now
    # that the FAB item column and FAB-scoped rules exist). Two sheets are
    # NEEDS_REVIEW, which is the correct and only honest outcome for either:
    #   * 8601-200-I is genuinely vector-only — it is in known_good to prove the
    #     contamination scan stays quiet on a clean sheet of the same family as
    #     202-I and 205-I.
    #   * 8601-151-A1 is the HYBRID case: a legible native title block on a page
    #     whose body is line geometry. Reading that title block must never talk
    #     the tool out of the review verdict.
    assert result.n_clean == 3
    assert result.n_review == expected_files - 3
    assert sum(f.b_count for f in result.files) == 0, "no false positives"


def test_job_details_round_trip_through_a_file(tmp_path):
    """Save job file -> open job file must preserve what was typed."""
    from autocheck.models import JobContext
    from autocheck.reference.context import save_job_context, load_job_context
    ctx = JobContext(job_number="8601", customer="CAPE ELECTRIC",
                     project_name="FRANKLIN FARMS 2", customer_po="S203726167")
    written = save_job_context(ctx, tmp_path / "job8601")
    assert written.suffix == ".yaml"
    back = load_job_context(written)
    assert back.job_number == "8601"
    assert back.customer == "CAPE ELECTRIC"
    assert back.project_name == "FRANKLIN FARMS 2"
    assert back.customer_po == "S203726167"
