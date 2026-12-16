# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The transport in a task's thread never freezes QGIS while the main thread deletes widgets (2026-12-16: a map closed
while its grants were being ended hung this suite for ten hours; ``field44/net/adapter.py``'s module docstring).

``transport_stress.py`` runs as a program of its own against a static server of its own, under a deadline: a deadlock
fails this test instead of hanging the suite. No field44 server is needed."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SECONDS = 20.0
DEADLINE = 120.0


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_requests_in_tasks_never_deadlock_with_widgets_deleted_on_the_main_thread(tmp_path: Path) -> None:
    (tmp_path / "x.txt").write_text("x", encoding="utf-8")
    port = _free_port()
    static = subprocess.Popen(  # noqa: S603 - this interpreter's own static server, on loopback
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(tmp_path)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30.0
        while True:
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1.0).close()
                break
            except OSError:
                assert time.monotonic() < deadline, "the static server never listened"
                time.sleep(0.1)
        try:
            run = subprocess.run(  # noqa: S603 - the suite's own program
                [
                    sys.executable,
                    str(HERE / "transport_stress.py"),
                    f"http://127.0.0.1:{port}/x.txt",
                    str(SECONDS),
                    "4",
                ],
                capture_output=True,
                text=True,
                timeout=DEADLINE,
                env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                check=False,
            )
        except subprocess.TimeoutExpired as hung:
            raise AssertionError(
                f"the transport deadlocked: no end after {DEADLINE:.0f} s of a {SECONDS:.0f} s run"
            ) from hung
        assert run.returncode == 0 and run.stdout.startswith("ok "), (
            run.returncode,
            run.stdout[-2000:],
            run.stderr[-2000:],
        )
    finally:
        static.kill()
        static.wait()
