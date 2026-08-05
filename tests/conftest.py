"""Session-level preconditions for the test suite.

**A test run without OCR proves almost nothing about this tool.** The
vector-text trap is AutoCheck's central defense: a sheet whose text is drawn as
line geometry has to be rasterized, OCR'd and flagged, and roughly a fifth of a
real job is in that class. Every assertion about what is on such a sheet reads
whatever OCR returned.

When the tesseract binary cannot be reached, ``ocr_page`` returns an empty list
— indistinguishable from "this page is blank". Tests that assert an error is
FOUND then fail (loudly, which is fine), but every test that asserts a clean
sheet stays clean passes for the wrong reason, having examined nothing.

That is exactly what happened: **Windows CI ran the whole suite with no
tesseract on PATH for sixteen builds.** The runner installed it so the build
could EMBED it, but a ``choco install`` cannot change the PATH of a step that is
already running, so the pytest step never saw it. The build's own self-test
passed throughout, because the frozen exe carries tesseract inside it — so the
product was fine and its verification was hollow.

So the suite refuses to run at all rather than report a green it has not earned.
"""

import pytest

from autocheck.extract.ocr import ocr_available


def pytest_collection_modifyitems(session, config, items):
    ok, why = ocr_available()
    if not ok:
        raise pytest.UsageError(
            f"OCR is unavailable ({why}), so this test run cannot verify the "
            "vector-text trap and would report a hollow pass.\n"
            "Install the tesseract BINARY (the pytesseract pip package is only "
            "a wrapper):\n"
            "  Linux : apt-get install -y tesseract-ocr\n"
            "  Windows: choco install tesseract, then put its directory on PATH"
        )
