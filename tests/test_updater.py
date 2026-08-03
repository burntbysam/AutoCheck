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
class TestWindowsSwapScript:
    """Sam clicked Update now: it reported success, nothing relaunched, and the
    old version was still there afterwards. Five defects, pinned here.
    """

    def _script(self, tmp_path):
        from autocheck.updater import _windows_swap_script
        new = tmp_path / "dl" / "AutoCheck.exe"
        new.parent.mkdir(parents=True, exist_ok=True)
        new.write_bytes(b"MZ new")
        target = tmp_path / "install" / "AutoCheck.exe"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"MZ old")
        path = _windows_swap_script(new, target, 4242)
        return path.read_text(encoding="utf-8")

    def test_it_renames_the_old_exe_instead_of_overwriting_it(self, tmp_path):
        """Windows forbids overwriting a held .exe but permits renaming one.
        Overwriting was the original failure and cannot come back."""
        s = self._script(tmp_path)
        assert 'move /y "%TGT%" "%OLD%"' in s, "old program is not moved aside"
        assert 'move /y "%NEW%" "%TGT%"' in s, "new program is not put in place"
        assert s.index('move /y "%TGT%" "%OLD%"') < s.index('move /y "%NEW%" "%TGT%"')

    def test_every_move_is_error_checked(self, tmp_path):
        """The original swallowed all output to nul and checked nothing, so a
        failed swap still reported success and relaunched the OLD binary."""
        s = self._script(tmp_path)
        assert s.count("if errorlevel 1") >= 2
        assert ":fail" in s
        assert "UPDATE NOT INSTALLED" in s

    def test_a_failed_swap_rolls_back(self, tmp_path):
        s = self._script(tmp_path)
        fail_block = s[s.index('move /y "%NEW%" "%TGT%"'):]
        assert 'move /y "%OLD%" "%TGT%"' in fail_block, "no rollback path"

    def test_it_writes_a_log(self, tmp_path):
        """A step that cannot report failure is worse than no step (CLAUDE.md).
        The original produced no trace at all, which is why the report was
        'it seems to install and then nothing happens'."""
        s = self._script(tmp_path)
        assert "%LOG%" in s
        assert "AutoCheck update helper" in s

    def test_it_does_not_use_timeout_which_needs_a_console(self, tmp_path):
        """Launched DETACHED there is no console, so `timeout` fails instantly
        and the wait loop spins."""
        s = self._script(tmp_path)
        assert "timeout /t" not in s
        assert "ping -n" in s

    def test_the_batch_file_has_exactly_CRLF_line_endings(self, tmp_path):
        """LOAD-BEARING, and a prime suspect for the original field failure.

        Text-mode writing with the default newline=None translates every "\n"
        to os.linesep. On Windows that turns the "\r\n" we write into
        "\r\r\n", cmd reads the label as "wait\r", every goto fails, and the
        helper dies having done nothing and said nothing. Invisible on Linux
        (os.linesep is "\n"), which is why it shipped. This assertion is
        checked on the Windows CI runner, where it would have gone red.
        """
        from autocheck.updater import _windows_swap_script
        new = tmp_path / "AutoCheck.exe"
        new.write_bytes(b"MZ")
        target = tmp_path / "install" / "AutoCheck.exe"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"MZ")
        raw = _windows_swap_script(new, target, 4242).read_bytes()
        assert raw.count(b"\r\r\n") == 0, "double CR: cmd cannot resolve labels"
        assert raw.count(b"\n") == raw.count(b"\r\n"), "a bare LF got through"
        assert raw.count(b"\r\n") > 20

    def test_it_does_not_delete_itself_mid_script(self, tmp_path):
        """cmd reads a batch file line by line; deleting it before the last line
        can make the next read fail."""
        s = self._script(tmp_path)
        assert 'del "%~f0"' not in s

    def test_it_does_not_poll_for_the_process_at_all(self, tmp_path):
        """THE failure Sam hit. The log from his PC stops dead after the three
        header lines — the next statement was a tasklist poll, which can block
        indefinitely on a locked-down corporate machine, so the helper sat there
        while the app reported the update installed.

        Renaming a RUNNING exe is allowed, so the swap never needed the app to
        be gone. The wait was cosmetic, and anything optional that can hang has
        to go."""
        s = self._script(tmp_path)
        # Only executable lines count - the rem block above explains WHY there
        # is no poll, and mentioning it there is the point.
        code = "\n".join(l for l in s.splitlines()
                         if not l.strip().lower().startswith("rem"))
        assert "tasklist" not in code, "process polling can hang; it is not needed"
        assert ":wait" not in code and "goto wait" not in code

    def test_every_step_is_logged_so_a_failure_can_be_located(self, tmp_path):
        """The first log told us only that the script had started. Each step now
        announces itself, so the next log says exactly where it stopped."""
        s = self._script(tmp_path)
        for step in ("waited for the app to close",
                     "moving the old program aside",
                     "installing the new program",
                     "swapped OK",
                     "relaunched"):
            assert step in s, f"no log line for: {step}"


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
        monkeypatch.setattr(u, "_pending_path",
                            lambda: Path("/nonexistent-root/x/pending.json"))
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
