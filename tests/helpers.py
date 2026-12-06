# SPDX-License-Identifier: GPL-2.0-or-later
"""Shared helpers for the Kittens tests.

Every ``tests/test_*.py`` runs in its own headless Blender (``tests/run.ps1``) and ends with::

    if __name__ == "__main__":
        helpers.run(globals())

which calls each ``test_*`` function and prints PASS / FAIL / SKIP. A test

- imports Kittens from this repository's source with :func:`kittens` (not the installed copy),
- writes files only into :func:`temp_dir` (its own temp folder, deleted by the runner afterwards),
- calls :func:`skip` when it needs something this machine does not have (game project, Godot).
"""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
import traceback
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMP_ENV = "KITTENS_TEST_TMP"  # set by run.ps1: this test file's own temp folder

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class Skip(Exception):
    """Raised by :func:`skip`: the test cannot run on this machine; the reason is printed."""


def skip(reason: str):
    """Stop the current test and mark it skipped with ``reason``."""
    raise Skip(reason)


_temp = None


def temp_dir() -> Path:
    """Return this test file's own temp folder (from run.ps1, else a new one). Write only in here."""
    global _temp
    if _temp is None:
        given = os.environ.get(TEMP_ENV)
        _temp = Path(given) if given else Path(tempfile.mkdtemp(prefix="kittens-test-"))
        _temp.mkdir(parents=True, exist_ok=True)
    return _temp


def kittens():
    """Import and return the ``kittens`` package from this repository's source."""
    return importlib.import_module("kittens")


def settings():
    """Return this machine's local settings (``kittens.core.settings.load()``)."""
    return importlib.import_module("kittens.core.settings").load()


def run(namespace: dict) -> None:
    """Run every ``test_*`` function in ``namespace`` in file order and print the results.

    Raises at the end when a test failed, so Blender (``--python-exit-code 1``) exits non-zero.
    """
    tests = [(name, value) for name, value in namespace.items() if name.startswith("test_") and callable(value)]
    failed = []
    for name, test in tests:
        try:
            test()
        except Skip as reason:
            print(f"SKIP {name}: {reason}")
        except Exception:  # noqa: BLE001 – report every failure, keep going
            failed.append(name)
            print(f"FAIL {name}")
            traceback.print_exc()
        else:
            print(f"PASS {name}")
    print(f"{len(tests) - len(failed)} of {len(tests)} passed or skipped")
    sys.stdout.flush()
    if failed:
        raise SystemExit(f"Failed: {', '.join(failed)}")
