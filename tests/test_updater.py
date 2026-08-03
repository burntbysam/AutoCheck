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

import pytest

from autocheck.updater import (
    check_for_update, download_update, update_url, verify_update,
)


def _publish(tmp_path, *, build_id="99.newbuild", script="RESULT: OK\n",
             exit_code=0, sha_override=None, name="AutoCheck"):
    """Write a fake update source (a directory — the network-share case)."""
    src = tmp_path / "updsrc"
    src.mkdir(exist_ok=True)
    binary = src / name
    binary.write_text(
        "#!/bin/sh\n"
        'echo "AutoCheck self-test"\n'
        f'echo "{script.strip()}"\n'
        f"exit {exit_code}\n"
    )
    binary.chmod(0o755)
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


def test_a_build_that_fails_its_own_selftest_is_refused(tmp_path):
    """The gate that matters: a build reporting no rules would call every
    drawing clean. Correct checksum is not enough — it must still work."""
    _publish(tmp_path, script="RESULT: FAILED", exit_code=1, name="AutoCheckBad")
    info = check_for_update()
    new = download_update(info, tmp_path / "dl")   # checksum is fine
    ok, detail = verify_update(new)
    assert not ok
    assert "self-test" in detail


def test_a_build_that_does_not_say_ok_is_refused(tmp_path):
    """Exit code 0 alone is not proof; the report must actually say OK."""
    _publish(tmp_path, script="something else entirely", exit_code=0,
             name="AutoCheckQuiet")
    info = check_for_update()
    new = download_update(info, tmp_path / "dl")
    ok, _ = verify_update(new)
    assert not ok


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
