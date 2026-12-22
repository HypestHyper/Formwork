"""Fail tests when a GTK signal handler raised (PyGObject only prints those, so they'd pass silently)."""
import os
import sys
import traceback

import pytest

# the tests read the interface in English, whatever the machine's language (formwork.i18n reads this on import)
os.environ["LANGUAGE"] = "en"

_errors: list[str] = []


def _hook(exc_type, exc, tb):
    _errors.append("".join(traceback.format_exception(exc_type, exc, tb)))


@pytest.fixture(autouse=True)
def no_swallowed_exceptions():
    _errors.clear()
    old = sys.excepthook
    sys.excepthook = _hook
    yield
    sys.excepthook = old
    assert not _errors, "exception inside a callback:\n" + "\n".join(_errors)
