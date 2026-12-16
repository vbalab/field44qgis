# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The transport's deadlock check, run as a program of its own by ``test_transport_threads.py`` (a hang must not take
the suite with it): the plugin's tasks send requests through :class:`field44.net.adapter.QgisTransport` while the main
thread builds and drops widget trees, as a map closing does. Before the fix of 2026-12-16 (``net/adapter.py``'s module
docstring) this froze within seconds on QGIS 3.40 and 4.4.

    python3 transport_stress.py URL SECONDS TASKS     # prints "ok requests=N trees=M", exit 0
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path


def main(url: str, seconds: float, workers: int) -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # the plugin's root: ``field44`` as QGIS imports it
    from qgis.core import QgsApplication

    app = QgsApplication([], True)
    app.initQgis()
    from qgis.PyQt.QtCore import QCoreApplication
    from qgis.PyQt.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

    from field44.net.adapter import QgisTransport
    from field44.net.tasks import TaskRegistry

    # An application made by Python is checked the same way (conftest.py's qgis_app); QGIS's own is made in C++.
    app.aboutToQuit.connect(_nothing)
    app.aboutToQuit.disconnect(_nothing)
    transport = QgisTransport("")
    stop = time.monotonic() + seconds
    counts: list[object] = []

    def work(_task: object) -> int:
        n = 0
        while time.monotonic() < stop:
            status, _headers, _body = transport.request("GET", url, {}, None, 10.0)
            if status != 200:
                raise RuntimeError(f"GET {url}: {status}")
            n += 1
        return n

    tasks = TaskRegistry()
    for _ in range(workers):
        tasks.start("field44: transport stress", work, done=counts.append, failed=counts.append)
    trees = 0
    while tasks.running:
        root = QWidget()
        layout = QVBoxLayout(root)
        for i in range(40):
            box = QWidget(root)
            QVBoxLayout(box).addWidget(QPushButton(str(i), box))
            layout.addWidget(box)
            layout.addWidget(QLabel(str(i), root))
        del layout, box, root  # the bindings delete the tree here, the GIL held, as close_map's panel goes
        trees += 1
        QCoreApplication.processEvents()
    failed = [c for c in counts if not isinstance(c, int)]
    print(
        f"failed: {failed}" if failed else f"ok requests={sum(c for c in counts if isinstance(c, int))} trees={trees}"
    )
    sys.stdout.flush()
    os._exit(1 if failed else 0)  # a standalone QGIS may crash tearing down (conftest.py's pytest_unconfigure)


def _nothing(*_args: object) -> None:
    """The slot connected and disconnected at once."""


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], float(sys.argv[2]), int(sys.argv[3])))
