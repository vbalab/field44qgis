# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""Polling (C5.2 rule 6, C7.2): a timer on the main thread starts one short hidden task at a time; no thread sleeps.

While something is going (a Run's job) the poller asks every :attr:`Poller.busy_s`; otherwise every
:attr:`Poller.idle_s`, and every :attr:`Poller.quiet_s` once nothing changed for :data:`QUIET_AFTER_S`. A failure
doubles the wait, up to :data:`BACKOFF_MAX_S`; an answer restores it. A tick while the last request is still out is
skipped, so a slow server never gets a pile of requests.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from qgis.PyQt.QtCore import QTimer

from .tasks import ApiTask, TaskRegistry

__all__ = ["BACKOFF_MAX_S", "QUIET_AFTER_S", "Poller"]

#: Quiet this long, the poller slows to its quiet pace, s.
QUIET_AFTER_S = 300.0
#: The longest wait after failures, s.
BACKOFF_MAX_S = 120.0


class Poller:
    """Asks ``fn`` again and again (the module docstring).

    Args:
        tasks: Where its tasks are kept.
        fn: The request, in a task: returns plain data.
        on_result: Called with each answer on the main thread; returns True when something changed or is going (the
            busy pace), False when all is still.
        on_error: Called with a failure on the main thread.
        busy_s: The pace while something is going.
        idle_s: The pace otherwise.
        quiet_s: The pace once quiet.
    """

    def __init__(
        self,
        tasks: TaskRegistry,
        fn: Callable[[ApiTask], Any],
        on_result: Callable[[Any], bool],
        on_error: Callable[[BaseException], None],
        *,
        busy_s: float = 1.5,
        idle_s: float = 5.0,
        quiet_s: float = 30.0,
    ) -> None:
        self._tasks = tasks
        self._fn = fn
        self._on_result = on_result
        self._on_error = on_error
        self.busy_s, self.idle_s, self.quiet_s = busy_s, idle_s, quiet_s
        self._timer = QTimer()
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.tick)
        self._out = False
        self._busy = False
        self._backoff = 0.0
        self._last_change = time.monotonic()

    def start(self, *, now: bool = True) -> None:
        """Start polling (at once with ``now``)."""
        self._schedule(0.0 if now else self._pace())

    def stop(self) -> None:
        """Stop polling (a request out still lands, and is ignored)."""
        self._timer.stop()
        self._backoff = -1.0

    def kick(self) -> None:
        """Ask now (after a Run, a Confirm): the busy pace begins."""
        self._busy = True
        self._last_change = time.monotonic()
        if self._backoff >= 0:
            self._schedule(0.0)

    def _pace(self) -> float:
        if self._backoff > 0:
            return self._backoff
        if self._busy:
            return self.busy_s
        quiet = time.monotonic() - self._last_change > QUIET_AFTER_S
        return self.quiet_s if quiet else self.idle_s

    def _schedule(self, seconds: float) -> None:
        if self._backoff < 0:
            self._backoff = 0.0
        self._timer.start(int(max(0.0, seconds) * 1000))

    def tick(self) -> None:
        """One poll (the timer's), unless the last one is still out."""
        if self._out:
            return
        self._out = True
        self._tasks.start("field44: poll", self._fn, done=self._done, failed=self._failed, hidden=True)

    def _done(self, result: Any) -> None:  # noqa: ANN401 - fn's
        self._out = False
        if self._backoff < 0:
            return
        self._backoff = 0.0
        self._busy = bool(self._on_result(result))
        if self._busy:
            self._last_change = time.monotonic()
        self._schedule(self._pace())

    def _failed(self, error: BaseException) -> None:
        self._out = False
        if self._backoff < 0:
            return
        self._on_error(error)
        self._backoff = min(BACKOFF_MAX_S, max(self.idle_s, self._backoff * 2 or self.idle_s))
        self._schedule(self._backoff)
