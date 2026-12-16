# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The plugin inside QGIS (C6.1 tier 3): a standalone ``QgsApplication`` (offscreen, a throwaway profile), the plugin
imported as QGIS imports it (the top-level ``field44``), and a running server named by a JSON file.

What ``pytest-qgis`` would give (``qgis_app``, a new project) is these few fixtures instead: no third-party package, and
the same file on QGIS 3.40, 3.44 (Qt5) and 4.x (Qt6). Run by ``in_container.sh`` inside the QGIS images; the server file
(``FIELD44_TEST_SERVER``: ``{base_url, key, python_key, map_id, sheet}``, keys of a throwaway test store, never real
ones) is written by whoever started the server. Without it every test is skipped, said once.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: The master password of the throwaway profile's authentication database (a test's, protecting test keys only).
MASTER = "field44-tests-master"  # noqa: S105 - a throwaway test profile's


def wait_until(
    predicate: Callable[[], Any], timeout_s: float = 60.0, what: str = "", detail: Callable[[], str] | None = None
) -> Any:  # noqa: ANN401
    """Process Qt's events until ``predicate()`` is truthy (its value), failing after ``timeout_s`` (with ``detail()``:
    what the dock last said, say)."""
    from qgis.PyQt.QtCore import QCoreApplication

    deadline = time.monotonic() + timeout_s
    while True:
        QCoreApplication.processEvents()
        found = predicate()
        if found:
            return found
        if time.monotonic() > deadline:
            said = detail() if detail is not None else ""
            raise AssertionError(f"timed out waiting for {what or predicate}" + (f": {said}" if said else ""))
        time.sleep(0.01)


@pytest.fixture(scope="session")
def qgis_app() -> Iterator[Any]:
    """QGIS, started once: GUI on (widgets), offscreen, a fresh profile, the authentication database unlocked."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from qgis.core import QgsApplication

    profile = tempfile.mkdtemp(prefix="field44-profile-")
    QgsApplication.setPrefixPath("/usr", True)
    app = QgsApplication([], True, profile)
    app.initQgis()
    # An application made by Python answers Qt's disconnectNotify through the bindings, which take the GIL: a request
    # ending in a task's thread would ask that, for the first time, while it holds a Qt lock the main thread may be
    # waiting for (field44/net/adapter.py's module docstring). Asked once here, the answer is remembered. QGIS's own
    # application is made in C++ and never asks.
    app.aboutToQuit.connect(_nothing)
    app.aboutToQuit.disconnect(_nothing)
    assert QgsApplication.authManager().setMasterPassword(MASTER, True)
    yield app  # never exitQgis(): a standalone QGIS often crashes tearing down (see pytest_unconfigure)


def _nothing(*_args: object) -> None:
    """The slot :func:`qgis_app` connects and disconnects at once."""


#: pytest's verdict, kept for :func:`pytest_unconfigure`.
_EXIT: list[int] = []


def pytest_sessionfinish(session: Any, exitstatus: Any) -> None:  # noqa: ANN401 - pytest's hook
    """Keep the run's exit status."""
    _EXIT.append(int(exitstatus))


def pytest_unconfigure(config: Any) -> None:  # noqa: ANN401 - pytest's hook
    """End the process with pytest's own verdict once its report and JUnit file are written: a standalone QGIS segfaults
    while Python tears its Qt objects down (exit 139 on 3.40, 3.44 and 4.4 after every test had passed), which would
    turn a green run red. ``FIELD44_SOFT_EXIT=1`` leaves the ordinary shutdown (to look at that crash)."""
    if _EXIT and os.environ.get("FIELD44_SOFT_EXIT") != "1":
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(_EXIT[-1])


class Server(dict):  # type: ignore[type-arg]  # the server file's members
    """The server file's members; its ``repr`` names no key (a failing test prints its fixtures' values)."""

    def __repr__(self) -> str:
        return f"Server({self.get('base_url')!r}, maps {self.get('map_id')!r} {self.get('map_id2')!r})"


@pytest.fixture(scope="session")
def server() -> Server:
    """The running server's address, its test keys and its map (the module docstring)."""
    named = os.environ.get("FIELD44_TEST_SERVER", "")
    if not named or not Path(named).is_file():
        pytest.skip("no server: set FIELD44_TEST_SERVER to its JSON file (tests_qgis/README.md)")
    return Server(json.loads(Path(named).read_text(encoding="utf-8")))


@pytest.fixture
def project(qgis_app: Any) -> Iterator[Any]:  # noqa: ANN401
    """QGIS's project, empty before and after the test."""
    from qgis.core import QgsProject

    p = QgsProject.instance()
    p.clear()
    yield p
    p.clear()
