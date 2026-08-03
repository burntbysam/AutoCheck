"""Text encoding must be explicit everywhere.

Found by a real 61-drawing run on a Windows shop PC: every markup the designer
opened read ``BOM â€” Item number(s) 1 are missing`` instead of ``BOM — Item
number(s) 1 are missing``. The rule YAMLs are UTF-8 and every rule message
contains an em dash; ``Path.read_text()`` with no encoding uses the *locale*
encoding, which is cp1252 on a stock Windows box. Invisible on Linux, 100%
reproducible on Windows — the same shape as the other Windows-only packaging
bugs in CLAUDE.md.

The static test is the one that matters: it pins the whole class of bug rather
than the single instance that happened to be reported.
"""

import ast
from pathlib import Path

SRC_DIRS = [Path("src/autocheck"), Path("installer")]

_TEXT_IO = {"read_text", "write_text", "open"}


def _py_files():
    for d in SRC_DIRS:
        yield from sorted(d.rglob("*.py"))


def _unencoded_text_io(src: str) -> list[tuple[int, str]]:
    """Calls that do text I/O without saying which encoding.

    Uses the AST, not a regex over lines: the encoding keyword is routinely
    thirteen lines below the opening paren, and a line-window heuristic either
    misses real offenders or invents fake ones.
    """
    out = []
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = fn.attr if isinstance(fn, ast.Attribute) else (
            fn.id if isinstance(fn, ast.Name) else None)
        if name not in _TEXT_IO:
            continue
        # fitz.open() is the PDF engine, not text I/O.
        if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) \
                and fn.value.id in {"fitz", "zipfile", "tarfile", "shutil"}:
            continue
        if any(k.arg == "encoding" for k in node.keywords):
            continue
        # Binary modes carry no encoding, by definition.
        mode = ""
        if name == "open" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
            mode = str(node.args[1].value)
        if "b" in mode:
            continue
        out.append((node.lineno, name))
    return out


def test_no_text_io_relies_on_the_locale_encoding():
    """A Windows box reads UTF-8 files as cp1252 unless we say otherwise."""
    offenders = []
    for path in _py_files():
        for lineno, name in _unencoded_text_io(path.read_text(encoding="utf-8")):
            offenders.append(f"{path}:{lineno}: {name}() with no encoding=")
    assert not offenders, (
        "Text I/O without an explicit encoding (reads/writes as cp1252 on "
        "Windows):\n  " + "\n  ".join(offenders)
    )


def test_rule_messages_survive_loading_as_real_utf8():
    """Behavioural pin: the em dash must arrive intact, not as mojibake."""
    from autocheck.rules.loader import load_rules

    rules = load_rules()
    assert rules, "no rules loaded"
    texts = []
    for r in rules:
        for v in r.params.values():
            if isinstance(v, str):
                texts.append(v)
        if r.message:
            texts.append(r.message)
    blob = "\n".join(texts)
    assert "—" in blob, "expected an em dash in the rule messages"
    assert "â€" not in blob, "mojibake: UTF-8 was decoded as cp1252"


def test_loader_reads_utf8_regardless_of_locale(tmp_path, monkeypatch):
    """Simulate the Windows failure directly: make the locale encoding cp1252
    and prove the loader still returns a correct em dash."""
    import locale

    defs = tmp_path / "defs"
    defs.mkdir()
    (defs / "t.yaml").write_text(
        "rules:\n"
        "  - id: T-DASH\n"
        "    title: Dash test\n"
        "    rule_class: intrinsic\n"
        "    templates: ['*']\n"
        "    check: field_populated\n"
        "    params:\n"
        "      field: job_number\n"
        "      message: 'TITLE BLOCK — dash survived.'\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(locale, "getpreferredencoding", lambda *a, **k: "cp1252")

    from autocheck.rules.loader import load_rules

    rules = load_rules(defs)
    assert rules[0].params["message"] == "TITLE BLOCK — dash survived."


def test_the_static_check_can_actually_fail():
    """A verification step that cannot fail is worse than none (CLAUDE.md).
    Prove the scanner flags the real bug and clears the real fix."""
    bad = "data = p.read_text()"
    good = 'data = p.read_text(encoding="utf-8")'
    wrapped = 'p.write_text(\n    "x",\n    encoding="utf-8",\n)'
    assert _unencoded_text_io(bad), "scanner missed an unencoded read"
    assert not _unencoded_text_io(good)
    # The line-window heuristic this replaced failed on exactly this shape.
    assert not _unencoded_text_io(wrapped)
    assert not _unencoded_text_io('doc = fitz.open("x.pdf")')
    assert not _unencoded_text_io('f = open("x.bin", "rb")')
