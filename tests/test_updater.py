"""Updater tests.

A bad update is far worse than no update: this tool's value is that a clean
stamp means something, so a build that silently lost its rules would report every
drawing as CLEAN. These tests pin the two gates that stop that shipping — the
published checksum and the new binary's own self-test — plus the rule that being
offline is normal and must stay silent.
"""

import hashlib
import json
import os
from pathlib import Path

import pytest

import autocheck.updater as u
from autocheck.updater import (
    check_for_update, download_update, update_url, verify_update,
)


def _publish(tmp_path, *, build_id="99.newbuild", sha_override=None,
             name="AutoCheck"):
    """Write a fake update source (a directory — the network-share case).

    The payload is inert bytes, not a script: a real executable cannot be faked
    portably (a #!/bin/sh stub gives WinError 216 on Windows). The verdict logic
    is tested separately by simulating the child process, which is the part that
    actually matters.
    """
    src = tmp_path / "updsrc"
    src.mkdir(exist_ok=True)
    binary = src / name
    binary.write_bytes(b"MZ fake AutoCheck payload for tests")
    sha = sha_override or hashlib.sha256(binary.read_bytes()).hexdigest()
    manifest = src / "latest.json"
    manifest.write_text(json.dumps({
        "version": "1.0.0", "build_id": build_id, "sha256": sha,
        "url": name, "notes": "test",
        # CI publishes the size, and the updater uses it to check there is room
        # to unpack. The fixture must mirror the real manifest or the check is
        # tested against a shape that never ships.
        "size": binary.stat().st_size,
    }))
    os.environ["AUTOCHECK_UPDATE_URL"] = str(manifest)
    return src, binary


@pytest.fixture(autouse=True)
def _clean_env():
    yield
    os.environ.pop("AUTOCHECK_UPDATE_URL", None)


def test_finds_a_newer_build(tmp_path):
    _publish(tmp_path)
    info = check_for_update()
    assert info is not None
    assert info.build_id == "99.newbuild"


def test_same_build_is_not_an_update(tmp_path):
    from autocheck.version import build_id
    _publish(tmp_path, build_id=build_id())
    assert check_for_update() is None


def test_tampered_download_is_refused(tmp_path):
    """A binary that does not match its published checksum must never install."""
    _publish(tmp_path, sha_override="0" * 64)
    info = check_for_update()
    with pytest.raises(RuntimeError, match="checksum"):
        download_update(info, tmp_path / "dl")


def _fake_run(monkeypatch, returncode, stdout):
    """Simulate running the downloaded binary's --selftest, portably."""
    import subprocess as sp

    class _Done:
        def __init__(self):
            self.returncode = returncode
            self.stdout = stdout
            self.stderr = ""

    monkeypatch.setattr(sp, "run", lambda *a, **k: _Done())


def test_a_build_that_fails_its_own_selftest_is_refused(tmp_path, monkeypatch):
    """The gate that matters: a build reporting no rules would call every
    drawing clean. Correct checksum is not enough — it must still work."""
    _fake_run(monkeypatch, 1, "AutoCheck self-test\n  FAIL: no rules\nRESULT: FAILED\n")
    ok, detail = verify_update(tmp_path / "whatever")
    assert not ok
    assert "self-test" in detail


def test_a_build_that_does_not_say_ok_is_refused(tmp_path, monkeypatch):
    """Exit code 0 alone is not proof; the report must actually say OK."""
    _fake_run(monkeypatch, 0, "something else entirely\n")
    ok, _ = verify_update(tmp_path / "whatever")
    assert not ok


def test_a_sound_build_is_accepted(tmp_path, monkeypatch):
    _fake_run(monkeypatch, 0, "AutoCheck self-test\nrules : 11\nRESULT: OK\n")
    ok, _ = verify_update(tmp_path / "whatever")
    assert ok


def test_a_binary_that_cannot_run_at_all_is_refused(tmp_path):
    """Not executable / wrong architecture must be refused, not installed."""
    dud = tmp_path / "dud.bin"
    dud.write_bytes(b"not an executable")
    ok, detail = verify_update(dud)
    assert not ok
    assert detail


def test_offline_is_silent_not_an_error():
    os.environ["AUTOCHECK_UPDATE_URL"] = "https://127.0.0.1:9/nothing/latest.json"
    assert check_for_update() is None


def test_updates_can_be_switched_off():
    os.environ["AUTOCHECK_UPDATE_URL"] = ""
    assert update_url() is None
    assert check_for_update() is None


def test_malformed_manifest_is_silent(tmp_path):
    bad = tmp_path / "latest.json"
    bad.write_text("this is not json")
    os.environ["AUTOCHECK_UPDATE_URL"] = str(bad)
    assert check_for_update() is None


def test_default_update_url_does_not_rely_on_releases_latest():
    """REGRESSION: the first version pointed at /releases/latest/download/…,
    which GitHub deliberately excludes prereleases from and which drifts to any
    future tagged version. The published build lives at a fixed tag."""
    from autocheck.updater import DEFAULT_UPDATE_URL
    assert "/releases/latest/" not in DEFAULT_UPDATE_URL
    assert "windows-latest-build" in DEFAULT_UPDATE_URL
    assert DEFAULT_UPDATE_URL.endswith("latest.json")


# --------------------------------------------------------------------------- #
# The Windows self-replacement (reported broken from a real shop PC)
# --------------------------------------------------------------------------- #
class TestInPlaceSwap:
    """The .cmd helper is GONE. It failed twice in the field and both times its
    log stopped after the header, so there was nothing to debug beyond "it
    started". Everything it did is done here instead, where a failure is an
    exception with a message.

    The Windows rule that makes this possible: a running .exe cannot be
    OVERWRITTEN, but it can be RENAMED. Move the old one aside and the name is
    free for the new one — no waiting for the process to exit.
    """

    def _files(self, tmp_path):
        new = tmp_path / "dl" / "AutoCheck.exe"
        new.parent.mkdir(parents=True, exist_ok=True)
        new.write_bytes(b"MZ new build")
        target = tmp_path / "install" / "AutoCheck.exe"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"MZ old build")
        return new, target

    def test_the_new_build_replaces_the_old_one(self, tmp_path):
        from autocheck.updater import _swap_in_place
        new, target = self._files(tmp_path)
        _swap_in_place(new, target)
        assert target.read_bytes() == b"MZ new build"

    def test_the_old_build_is_renamed_not_overwritten(self, tmp_path):
        """Renaming is the whole trick — overwriting a running exe is refused
        by Windows, which is what broke the original."""
        import os
        from autocheck.updater import _swap_in_place
        new, target = self._files(tmp_path)
        seen = []
        real_replace = os.replace
        def spy(a, b):
            seen.append((str(a), str(b)))
            return real_replace(a, b)
        os.replace = spy
        try:
            _swap_in_place(new, target)
        finally:
            os.replace = real_replace
        assert seen, "the running program was never moved aside"
        assert seen[0][0] == str(target)
        assert seen[0][1].endswith(".old")

    def test_a_failed_install_rolls_back(self, tmp_path, monkeypatch):
        """If the new file cannot be put in place, the working copy must come
        back. Leaving no executable at all is the worst possible outcome."""
        import autocheck.updater as u
        new, target = self._files(tmp_path)

        def boom(src, dst):
            raise OSError("disk full")

        monkeypatch.setattr(u.shutil, "move", boom)
        with pytest.raises(OSError, match="disk full"):
            u._swap_in_place(new, target)
        assert target.is_file(), "rollback failed - no program left"
        assert target.read_bytes() == b"MZ old build"

    def test_a_stale_old_file_does_not_block_the_swap(self, tmp_path):
        from autocheck.updater import _swap_in_place
        new, target = self._files(tmp_path)
        target.with_name(target.name + ".old").write_bytes(b"stale")
        _swap_in_place(new, target)
        assert target.read_bytes() == b"MZ new build"

    def test_every_step_is_logged(self, tmp_path, monkeypatch):
        """The log is why the field failures were diagnosable at all."""
        import autocheck.updater as u
        log = tmp_path / "update.log"
        monkeypatch.setattr(u, "update_log_path", lambda: log)
        new, target = self._files(tmp_path)
        u._swap_in_place(new, target)
        text = log.read_text(encoding="utf-8")
        assert "moving the running program aside" in text
        assert "installing the new program" in text
        assert "swapped OK" in text

    def test_a_missing_download_is_refused_with_a_clear_message(self, tmp_path):
        from autocheck.updater import apply_update
        _new, target = self._files(tmp_path)
        with pytest.raises(FileNotFoundError, match="no longer at"):
            apply_update(tmp_path / "gone.exe", target)

    def test_the_relaunch_is_deferred_until_the_window_has_closed(self, tmp_path,
                                                                  monkeypatch):
        """Swapping in-process means the new copy would otherwise start while
        the old window is still open."""
        import autocheck.updater as u
        new, target = self._files(tmp_path)
        # NOT monkeypatch.setattr(os, "name", ...): pathlib reads that same
        # attribute to choose its Path flavour, and faking it globally breaks
        # every path operation for the rest of the session.
        monkeypatch.setattr(u, "_is_windows", lambda: True)
        monkeypatch.setattr(u, "_relaunch_after_exit", None)
        started = []
        monkeypatch.setattr(u.subprocess, "Popen",
                            lambda *a, **k: started.append(a) or None)
        u.apply_update(new, target)
        assert not started, "relaunched too early"
        u.finish_update()
        assert started, "never relaunched"

    def test_cleanup_removes_a_leftover_old_binary(self, tmp_path):
        from autocheck.updater import cleanup_old_binary
        target = tmp_path / "AutoCheck.exe"
        target.write_bytes(b"MZ")
        leftover = tmp_path / "AutoCheck.exe.old"
        leftover.write_bytes(b"MZ old")
        cleanup_old_binary(target)
        assert not leftover.exists()
        assert target.exists()


class TestPendingUpdateMarker:
    """The worst part of the report: the app said it had updated and had not."""

    def _isolate(self, tmp_path, monkeypatch):
        import autocheck.updater as u
        monkeypatch.setattr(u, "_pending_path",
                            lambda: tmp_path / "pending_update.json")

    def test_no_marker_means_nothing_to_say(self, tmp_path, monkeypatch):
        from autocheck.updater import check_pending_update
        self._isolate(tmp_path, monkeypatch)
        assert check_pending_update() is None

    def test_a_build_that_did_not_take_is_reported(self, tmp_path, monkeypatch):
        from autocheck.updater import (UpdateInfo, check_pending_update,
                                       mark_pending_update)
        self._isolate(tmp_path, monkeypatch)
        mark_pending_update(UpdateInfo(version="9.9.9", build_id="999.deadbee",
                                       sha256="x", url="y"))
        msg = check_pending_update()
        assert msg and "did not take effect" in msg
        assert "999.deadbee" in msg
        assert "unchanged and safe to use" in msg

    def test_the_message_appears_once_and_never_nags(self, tmp_path, monkeypatch):
        from autocheck.updater import (UpdateInfo, check_pending_update,
                                       mark_pending_update)
        self._isolate(tmp_path, monkeypatch)
        mark_pending_update(UpdateInfo(version="9.9.9", build_id="999.deadbee",
                                       sha256="x", url="y"))
        assert check_pending_update()
        assert check_pending_update() is None

    def test_a_successful_update_says_nothing(self, tmp_path, monkeypatch):
        from autocheck.updater import (UpdateInfo, check_pending_update,
                                       mark_pending_update)
        from autocheck.version import build_id
        self._isolate(tmp_path, monkeypatch)
        mark_pending_update(UpdateInfo(version="1.0.0", build_id=build_id(),
                                       sha256="x", url="y"))
        assert check_pending_update() is None

    def test_bookkeeping_never_blocks_an_update(self, tmp_path, monkeypatch):
        """Marking must not raise even if the settings folder is unwritable."""
        import autocheck.updater as u
        from autocheck.updater import UpdateInfo, mark_pending_update
        blocker = tmp_path / "blocker"
        blocker.write_text("not a directory", encoding="utf-8")
        monkeypatch.setattr(u, "_pending_path",
                            lambda: blocker / "sub" / "pending.json")
        mark_pending_update(UpdateInfo(version="1", build_id="2",
                                       sha256="x", url="y"))


class TestRunningLocationAdvice:
    """Sam's copy runs from
    C:\\Users\\...\\OneDrive - nVent Management Company\\Desktop\\AutoCheck.exe.
    A synced folder is hostile to swapping a 130 MB executable: OneDrive can
    hold the file open while it uploads it. Saying so is more use than a
    generic 'could not be replaced'.
    """

    def test_a_onedrive_folder_is_named_as_the_likely_cause(self, monkeypatch):
        import autocheck.updater as u
        monkeypatch.setattr(
            u.sys, "executable",
            r"C:\Users\E3051350\OneDrive - nVent Management Company\Desktop\AutoCheck.exe")
        msg = u.running_location_advice()
        assert "OneDrive" in msg
        assert "C:\\AutoCheck" in msg

    def test_a_plain_local_folder_gets_the_generic_advice(self, monkeypatch):
        import autocheck.updater as u
        monkeypatch.setattr(u.sys, "executable", r"C:\AutoCheck\AutoCheck.exe")
        msg = u.running_location_advice()
        assert "OneDrive" not in msg
        assert "could not be replaced" in msg

    def test_the_failure_message_carries_the_advice(self, tmp_path, monkeypatch):
        import autocheck.updater as u
        monkeypatch.setattr(u, "_pending_path", lambda: tmp_path / "p.json")
        monkeypatch.setattr(
            u.sys, "executable",
            r"C:\Users\x\OneDrive - Contoso\Desktop\AutoCheck.exe")
        u.mark_pending_update(u.UpdateInfo(version="9", build_id="999.x",
                                           sha256="s", url="u"))
        msg = u.check_pending_update()
        assert msg and "OneDrive" in msg


class TestStagingFallback:
    """A failed swap must never leave the user with nothing.

    AutoCheck cannot fix every locked-down or cloud-synced folder from the
    inside, so when the swap fails the verified download is parked next to the
    current program: replacing it is then a rename, not another 130 MB
    download over a shop connection.
    """

    def test_it_lands_next_to_the_current_program(self, tmp_path):
        from autocheck.updater import stage_beside_current
        new = tmp_path / "dl" / "AutoCheck.exe"
        new.parent.mkdir(parents=True)
        new.write_bytes(b"MZ new")
        target = tmp_path / "install" / "AutoCheck.exe"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"MZ old")

        staged = stage_beside_current(new, target)
        assert staged == target.with_name("AutoCheck-new.exe")
        assert staged.read_bytes() == b"MZ new"
        assert target.read_bytes() == b"MZ old", "current version must be untouched"

    def test_it_falls_back_when_the_program_folder_is_not_writable(self, tmp_path,
                                                                  monkeypatch):
        from autocheck.updater import stage_beside_current
        new = tmp_path / "AutoCheck.exe"
        new.write_bytes(b"MZ new")
        home = tmp_path / "home"
        (home / "Desktop").mkdir(parents=True)
        monkeypatch.setattr(Path, "home", staticmethod(lambda: home))

        blocked = tmp_path / "blocker"
        blocked.write_text("not a directory", encoding="utf-8")
        staged = stage_beside_current(new, blocked / "AutoCheck.exe")
        assert staged is not None
        assert staged.parent == home / "Desktop"
        assert staged.read_bytes() == b"MZ new"

    def test_it_reports_failure_rather_than_pretending(self, tmp_path, monkeypatch):
        from autocheck.updater import stage_beside_current
        new = tmp_path / "AutoCheck.exe"
        new.write_bytes(b"MZ new")
        blocked = tmp_path / "blocker"
        blocked.write_text("not a directory", encoding="utf-8")
        monkeypatch.setattr(Path, "home", staticmethod(lambda: blocked / "h"))
        assert stage_beside_current(new, blocked / "AutoCheck.exe") is None


# --------------------------------------------------------------------------- #
# Say the folder is a problem BEFORE the download, not after the swap fails
# --------------------------------------------------------------------------- #
class TestLocationWarningIsForwardLooking:
    """running_location_advice() only ever appeared once an update had already
    failed — after a 130 MB download over a shop connection. AutoCheck knows the
    answer at startup and moving the file takes ten seconds."""

    def test_a_onedrive_folder_is_named_before_updating(self, monkeypatch):
        monkeypatch.setattr(
            u.sys, "executable",
            r"C:\Users\E3051350\OneDrive - nVent Management Company\Desktop\AutoCheck.exe")
        warn = u.location_warning()
        assert "OneDrive" in warn
        assert "C:\\AutoCheck" in warn, "must say where to put it"

    def test_a_network_share_is_named_before_updating(self, monkeypatch):
        monkeypatch.setattr(u.sys, "executable",
                            r"\\fileserver\tools\autocheck\AutoCheck.exe")
        assert "network location" in u.location_warning()

    def test_an_ordinary_local_folder_says_nothing_at_all(self, monkeypatch):
        """The ordinary case must be silent. A warning that always shows is
        one nobody reads — the run-summary PARTIAL banner taught us that."""
        monkeypatch.setattr(u.sys, "executable", r"C:\AutoCheck\AutoCheck.exe")
        assert u.location_warning() == ""

    def test_the_post_failure_advice_still_works(self, monkeypatch):
        """Both callers share hostile_location(); neither may regress."""
        monkeypatch.setattr(u.sys, "executable",
                            r"C:\Users\x\OneDrive\Desktop\AutoCheck.exe")
        assert "OneDrive" in u.running_location_advice()
        monkeypatch.setattr(u.sys, "executable", r"C:\AutoCheck\AutoCheck.exe")
        assert "could not be replaced" in u.running_location_advice()


# --------------------------------------------------------------------------- #
# A staged update must not send the user back for another download
# --------------------------------------------------------------------------- #
class TestPendingUpdateKnowsAboutAStagedFile:
    def _pending_in(self, tmp_path, monkeypatch):
        p = tmp_path / "pending_update.json"
        monkeypatch.setattr(u, "_pending_path", lambda: p)
        return p

    def test_it_points_at_the_file_already_downloaded(self, tmp_path, monkeypatch):
        self._pending_in(tmp_path, monkeypatch)
        staged = tmp_path / "AutoCheck-new.exe"
        staged.write_bytes(b"MZ")
        monkeypatch.setattr(u, "build_id", lambda: "14.old")
        u.mark_pending_update(
            u.UpdateInfo(version="1.0.0", build_id="17.new", url="x", sha256=""),
            staged=staged)

        msg = u.check_pending_update()
        assert msg is not None
        assert str(staged) in msg, "must name the file that is already there"
        assert "rename" in msg.lower()
        assert "Downloading AutoCheck.exe again" not in msg, (
            "a verified copy is already beside the exe - do not ask for another")

    def test_without_a_staged_file_it_still_says_download_again(self, tmp_path, monkeypatch):
        self._pending_in(tmp_path, monkeypatch)
        monkeypatch.setattr(u, "build_id", lambda: "14.old")
        u.mark_pending_update(
            u.UpdateInfo(version="1.0.0", build_id="17.new", url="x", sha256=""))
        msg = u.check_pending_update()
        assert msg and "Downloading AutoCheck.exe again" in msg

    def test_a_staged_path_that_has_since_gone_falls_back(self, tmp_path, monkeypatch):
        """The user may have already used it, or cleaned it up."""
        self._pending_in(tmp_path, monkeypatch)
        monkeypatch.setattr(u, "build_id", lambda: "14.old")
        u.mark_pending_update(
            u.UpdateInfo(version="1.0.0", build_id="17.new", url="x", sha256=""),
            staged=tmp_path / "gone.exe")
        msg = u.check_pending_update()
        assert msg and "Downloading AutoCheck.exe again" in msg

    def test_a_successful_update_still_says_nothing(self, tmp_path, monkeypatch):
        self._pending_in(tmp_path, monkeypatch)
        monkeypatch.setattr(u, "build_id", lambda: "17.new")
        u.mark_pending_update(
            u.UpdateInfo(version="1.0.0", build_id="17.new", url="x", sha256=""),
            staged=tmp_path / "AutoCheck-new.exe")
        assert u.check_pending_update() is None


# --------------------------------------------------------------------------- #
# The catastrophic case: no executable left at all
# --------------------------------------------------------------------------- #
def test_a_failed_rollback_tells_the_user_which_file_to_rename_back(
        tmp_path, monkeypatch):
    """If the program is renamed aside and the new one cannot take its place,
    and the rollback ALSO fails, there is no AutoCheck.exe. That must never
    surface as a generic "update failed" - it is the only outcome that leaves
    the user with no working tool."""
    target = tmp_path / "AutoCheck.exe"
    target.write_bytes(b"MZ-old")
    new = tmp_path / "new" / "AutoCheck.exe"
    new.parent.mkdir()
    new.write_bytes(b"MZ-new")

    def no_move(*a, **k):
        raise OSError("access denied")

    def no_rollback(*a, **k):
        raise OSError("rollback denied")

    monkeypatch.setattr(u.shutil, "move", no_move)
    real_replace = u.os.replace
    calls = {"n": 0}

    def replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 1:
            return real_replace(src, dst)   # the move-aside succeeds
        return no_rollback()                # the rollback does not

    monkeypatch.setattr(u.os, "replace", replace)

    with pytest.raises(RuntimeError) as exc:
        u._swap_in_place(new, target)

    msg = str(exc.value)
    assert "could not put the original program back" in msg
    assert f"{target}.old" in msg, "must name the file to rename back"
    assert str(target) in msg, "must name what to rename it to"


# --------------------------------------------------------------------------- #
# Closing the window mid-swap must not leave the shop with no program
# --------------------------------------------------------------------------- #
class TestTheWindowRefusesToCloseDuringTheSwap:
    """Found by independent verification, not by me.

    `_swap_in_place` renames the running program aside and then moves the new
    one into its name. Between those two steps there is NO AutoCheck.exe. The
    swap runs on a daemon thread, so destroying the window kills the process
    outright — no exception, so not even the rollback runs. Short window, worst
    possible outcome.
    """

    @pytest.fixture(autouse=True)
    def _needs_tk(self):
        """Importing the GUI needs Tk to exist. This dev container ships
        without it, so these skip here and run on the Windows CI runner — the
        platform this guard actually protects. The structural tests below run
        everywhere and do not depend on Tk."""
        pytest.importorskip("tkinter",
                            reason="no Tk in this interpreter; CI runs these")

    def _app(self):
        """A stand-in carrying only the state and method under test, so this
        does not need a display. The real method is bound to it unchanged, so
        it cannot drift from what ships."""
        from autocheck.gui import AutoCheckApp

        class Fake:
            on_close = AutoCheckApp.on_close

            def __init__(self):
                self._swapping = False
                self._updating = False
                self.destroyed = False
                self.master = self
                self.warned = None
                self.asked = None

            def destroy(self):
                self.destroyed = True

        return Fake()

    def test_it_will_not_close_while_the_program_file_is_being_replaced(
            self, monkeypatch):
        import autocheck.gui as g
        app = self._app()
        app._swapping = True
        monkeypatch.setattr(g.messagebox, "showwarning",
                            lambda *a, **k: app.__setattr__("warned", a))
        assert app.on_close() is False
        assert not app.destroyed, "closing mid-swap leaves no working AutoCheck"
        assert app.warned is not None, "the user must be told why it will not close"

    def test_a_download_may_be_abandoned_after_confirming(self, monkeypatch):
        """Nothing has been touched yet during a download, so this one is the
        user's call — but it is a long download, so it asks first."""
        import autocheck.gui as g
        app = self._app()
        app._updating = True

        monkeypatch.setattr(g.messagebox, "askokcancel", lambda *a, **k: False)
        assert app.on_close() is False
        assert not app.destroyed

        monkeypatch.setattr(g.messagebox, "askokcancel", lambda *a, **k: True)
        assert app.on_close() is True
        assert app.destroyed

    def test_an_idle_window_closes_immediately(self):
        """No update in flight must mean no dialog at all."""
        app = self._app()
        assert app.on_close() is True
        assert app.destroyed


class TestTheCloseGuardIsActuallyWired:
    """Structural guards, readable without Tk so they run on every platform.

    The behavioural tests above need a Tk import and skip without one. These
    parse the shipped source, so the wiring itself can never quietly disappear
    on the machine where the tests do run.
    """

    SRC = Path("src/autocheck/gui.py").read_text(encoding="utf-8")

    def test_the_os_close_button_is_intercepted(self):
        """Without this the close button destroys the window unconditionally,
        swap in progress or not."""
        assert 'protocol("WM_DELETE_WINDOW"' in self.SRC, (
            "the window's close button is not intercepted at all")
        assert "app.on_close" in self.SRC

    def test_the_swap_flag_is_cleared_in_a_finally(self):
        """If the flag stuck on after a failure the window could never close."""
        import ast
        tree = ast.parse(self.SRC)
        worker = next(n for n in ast.walk(tree)
                      if isinstance(n, ast.FunctionDef) and n.name == "_update_worker")
        tries = [n for n in ast.walk(worker) if isinstance(n, ast.Try) and n.finalbody]
        cleared = any(
            "self._swapping = False" in ast.unparse(t.finalbody) for t in tries)
        assert cleared, ("_swapping must be cleared in a finally, or a failed "
                         "swap locks the window shut for good")

    def test_the_swap_is_flagged_around_apply_update_only(self):
        """Flagging the whole worker would block closing during the download
        too, which is a long wait the user is entitled to abandon."""
        import ast
        tree = ast.parse(self.SRC)
        worker = next(n for n in ast.walk(tree)
                      if isinstance(n, ast.FunctionDef) and n.name == "_update_worker")
        body = ast.unparse(worker)
        before, _, after = body.partition("self._swapping = True")
        assert "download_update" in before, "the download must not be guarded"
        assert "apply_update" in after.split("self._swapping = False")[0], (
            "the guard must cover apply_update")


# --------------------------------------------------------------------------- #
# Retried downloads must not silently eat the disk
# --------------------------------------------------------------------------- #
def test_previous_download_folders_are_cleared(tmp_path, monkeypatch):
    """Each attempt lands ~130 MB in its own temp folder. A user retrying a
    failing swap (the OneDrive case) loses a gigabyte without noticing."""
    monkeypatch.setattr(u.tempfile, "gettempdir", lambda: str(tmp_path))

    stale = tmp_path / "autocheck-update-oldone"
    stale.mkdir()
    (stale / "AutoCheck.exe").write_bytes(b"x" * 1000)
    unrelated = tmp_path / "something-else"
    unrelated.mkdir()
    (unrelated / "keep.txt").write_text("keep", encoding="utf-8")

    src = tmp_path / "src"
    src.mkdir()
    (src / "AutoCheck").write_bytes(b"MZ-new")
    info = u.UpdateInfo(version="1.0.0", build_id="17.new",
                        url=str(src / "AutoCheck"), sha256="")

    got = u.download_update(info)
    assert got.exists()
    assert not stale.exists(), "previous download folders must be cleared"
    assert unrelated.exists(), "only our own temp folders may be touched"


def test_an_explicit_dest_dir_is_never_cleaned(tmp_path):
    """Callers passing their own directory (the tests, mostly) must not have
    the whole temp folder swept out from under them."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "AutoCheck").write_bytes(b"MZ-new")
    dest = tmp_path / "dest"
    info = u.UpdateInfo(version="1.0.0", build_id="17.new",
                        url=str(src / "AutoCheck"), sha256="")
    assert u.download_update(info, dest_dir=dest).exists()


def test_retrying_after_a_catastrophic_failure_still_hands_over_the_file(
        tmp_path, monkeypatch):
    """Verifier's edge case: if a double failure left no target at all, a retry
    hits FileNotFoundError inside the swap. That must degrade to the hand-over
    path, not to a bare crash. Pinned as deliberately-fine rather than
    accidentally-fine."""
    target = tmp_path / "AutoCheck.exe"          # deliberately absent
    new = tmp_path / "new" / "AutoCheck.exe"
    new.parent.mkdir()
    new.write_bytes(b"MZ-new")

    monkeypatch.setattr(u, "_is_windows", lambda: True)
    with pytest.raises(OSError):
        u.apply_update(new, target=target)

    # and the download is still on disk to be handed over
    assert new.exists(), "a failed swap must not consume the download"


# --------------------------------------------------------------------------- #
# A onefile build unpacks itself to run, so it needs room BEFORE the download
# --------------------------------------------------------------------------- #
class TestThereIsRoomToInstall:
    """From Sam's PC, build 21: 'No module named pydantic_core._pydantic_core'
    out of a binary whose archive demonstrably CONTAINS that module, alongside
    PyInstaller failing to remove its own _MEI temp directory.

    A onefile executable extracts its whole payload into %TEMP% on every start.
    That extraction does not fail cleanly when the disk is full — it leaves
    files missing, and Python reports whichever module it happened to lose. The
    error names a module; the cause is the drive.
    """

    def test_it_refuses_when_the_temp_drive_is_too_small(self, tmp_path, monkeypatch):
        import shutil as sh
        monkeypatch.setattr(u.tempfile, "gettempdir", lambda: str(tmp_path))
        monkeypatch.setattr(
            u.shutil, "disk_usage",
            lambda p: sh._ntuple_diskusage(total=10**9, used=10**9, free=50 * 10**6))
        info = u.UpdateInfo(version="1.0.0", build_id="22.x", sha256="",
                            url="unused", size=135_902_683)
        with pytest.raises(RuntimeError, match="Not enough free space"):
            u.download_update(info)

    def test_the_message_names_the_drive_and_the_shortfall(self, tmp_path, monkeypatch):
        import shutil as sh
        monkeypatch.setattr(u.shutil, "disk_usage",
                            lambda p: sh._ntuple_diskusage(total=10**9, used=10**9,
                                                           free=50 * 10**6))
        with pytest.raises(RuntimeError) as exc:
            u._check_room_for(135_902_683, tmp_path)
        msg = str(exc.value)
        assert str(tmp_path) in msg, "must name where the space is needed"
        assert "0.1 GB free" in msg and "0.4 GB is needed" in msg
        assert "_MEI" in msg, "must say what is safe to delete"

    def test_plenty_of_room_is_silent(self, tmp_path):
        u._check_room_for(135_902_683, tmp_path)   # must not raise

    def test_an_unknown_size_never_blocks_an_update(self, tmp_path):
        """Older manifests carry no size. Absence of information is not a
        reason to refuse — the checksum and self-test still gate the install."""
        u._check_room_for(0, tmp_path)

    def test_a_failed_probe_never_blocks_an_update(self, tmp_path, monkeypatch):
        def boom(_p):
            raise OSError("cannot stat")
        monkeypatch.setattr(u.shutil, "disk_usage", boom)
        u._check_room_for(135_902_683, tmp_path)

    def test_the_published_size_is_carried_from_the_manifest(self, tmp_path):
        """The check is worthless if the size never arrives."""
        src, _binary = _publish(tmp_path, build_id="22.sized")
        info = check_for_update()
        assert info is not None
        assert info.size > 0, "size must be read from latest.json"


def test_a_build_that_cannot_start_is_reported_as_such(tmp_path, monkeypatch):
    """'Failed its self-test' and 'could not start at all' have different
    fixes. Reporting the second as the first sends the user hunting for a bad
    build when the real problem is their disk or their antivirus."""
    _fake_run(monkeypatch, 1,
              "Failed to execute script 'launcher' due to unhandled exception:\n"
              "ModuleNotFoundError: No module named 'pydantic_core._pydantic_core'\n")
    ok, detail = verify_update(tmp_path / "AutoCheck.exe")
    assert not ok
    assert "could not start" in detail
    assert "Temp" in detail
    assert "disk space" in detail or "security software" in detail
    assert "self-test" not in detail, "that framing points at the wrong culprit"


def test_a_genuinely_bad_build_is_still_called_a_bad_build(tmp_path, monkeypatch):
    """The opposite direction: a build that RUNS but reports failure — e.g. one
    that lost its rules — must still be named as such. That is the gate this
    whole mechanism exists for."""
    _fake_run(monkeypatch, 1, "AutoCheck self-test\n  rules: 0\nRESULT: FAILED\n")
    ok, detail = verify_update(tmp_path / "AutoCheck.exe")
    assert not ok
    assert "self-test" in detail
