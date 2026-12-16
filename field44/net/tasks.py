# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""Work off the main thread (C5.2): every request runs in a ``QgsTask``, and only its ``finished`` (on the main
thread) touches layers, the project or widgets.

A task runs a plain function (``fn(task) -> result``: ids, dicts, bytes, paths; never a layer, a widget or ``iface``)
and hands its result, or the exception it raised, to the callbacks given with it, on the main thread. Tasks are kept
in a :class:`TaskRegistry` until they end: a task Python no longer references can be collected mid-run, and QGIS's
task made from a bare function swallows its exceptions. Cancelling a task stops the plugin between requests (the
function asks :meth:`ApiTask.isCanceled`); it never stops work on the server, which has its own Stop.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from qgis.core import Qgis, QgsApplication, QgsMessageLog, QgsTask

from ..compat import hidden_task_flags
from ..core.redact import redact

__all__ = ["ApiTask", "TaskRegistry"]


class ApiTask(QgsTask):
    """One piece of work off the main thread (the module docstring).

    Args:
        description: What QGIS's task list shows.
        fn: The work, given the task (to ask :meth:`isCanceled`).
        done: Called with the result on the main thread.
        failed: Called with the exception on the main thread.
        hidden: Kept out of QGIS's task list (a poll).
    """

    def __init__(
        self,
        description: str,
        fn: Callable[[ApiTask], Any],
        *,
        done: Callable[[Any], None] | None = None,
        failed: Callable[[BaseException], None] | None = None,
        hidden: bool = False,
    ) -> None:
        if hidden:
            super().__init__(description, hidden_task_flags())
        else:
            super().__init__(description)
        self._fn = fn
        self._done = done
        self._failed = failed
        #: Called last, whatever happened (the registry forgets the task).
        self.on_end: Callable[[ApiTask], None] | None = None
        self.result: Any = None
        self.error: BaseException | None = None

    def drop_callbacks(self) -> None:
        """Forget the callbacks: the outcome, when it comes, goes nowhere."""
        self._done = None
        self._failed = None

    def run(self) -> bool:
        """The work (in the task's thread)."""
        try:
            self.result = self._fn(self)
        except Exception as err:  # noqa: BLE001 - handed to the main thread's callback, never swallowed
            self.error = err
            return False
        return True

    def finished(self, result: bool) -> None:
        """Hand the outcome to the callbacks (QGIS calls this on the main thread).

        Nothing may escape from here: an exception out of a virtual method QGIS calls makes PyQt abort QGIS itself
        (seen in the QGIS tier when a callback reached a dock already deleted). A callback's failure is logged instead.
        """
        try:
            if result and self.error is None:
                if self._done is not None:
                    self._done(self.result)
            elif self._failed is not None:
                self._failed(self.error if self.error is not None else InterruptedError(self.description()))
        except Exception as err:  # noqa: BLE001 - see the docstring
            QgsMessageLog.logMessage(
                redact(f"{self.description()}: its callback failed: {type(err).__name__}: {err}"),
                "field44",
                level=Qgis.MessageLevel.Critical,
                notifyUser=False,
            )
        finally:
            if self.on_end is not None:
                self.on_end(self)


class TaskRegistry:
    """The tasks the plugin started, kept until each ends (the module docstring)."""

    def __init__(self) -> None:
        self._live: set[ApiTask] = set()

    def start(
        self,
        description: str,
        fn: Callable[[ApiTask], Any],
        *,
        done: Callable[[Any], None] | None = None,
        failed: Callable[[BaseException], None] | None = None,
        hidden: bool = False,
    ) -> ApiTask:
        """Start ``fn`` in a task (:class:`ApiTask`'s arguments); the task."""

        task = ApiTask(description, fn, done=done, failed=failed, hidden=hidden)
        task.on_end = self._live.discard
        self._live.add(task)
        QgsApplication.taskManager().addTask(task)
        return task

    def cancel_all(self) -> None:
        """Cancel every task still going (the plugin unloads, the person signs out); their callbacks are dropped, so
        nothing lands on widgets that are going away."""
        for task in list(self._live):
            task.drop_callbacks()
            task.cancel()

    @property
    def running(self) -> int:
        """How many tasks are still going."""
        return len(self._live)
