# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The plugin's log: QGIS's message log under the tag ``field44`` (View › Panels › Log Messages), every line redacted
first (:mod:`.core.redact`: no key, no grant token, no coordinate), the server's request id on an error's line, and the
last :data:`KEEP` lines kept for the diagnostics the person may copy (C5.7)."""

from __future__ import annotations

import threading
from collections import deque

from qgis.core import Qgis, QgsMessageLog

from .core.redact import redact

__all__ = ["KEEP", "TAG", "Log"]

#: The message log's tab.
TAG = "field44"
#: Lines kept for the diagnostics.
KEEP = 200


class Log:
    """The log (the module docstring); safe to call from a task's thread (QGIS's message log is)."""

    def __init__(self) -> None:
        self._lines: deque[str] = deque(maxlen=KEEP)
        self._lock = threading.Lock()

    def _say(self, level: Qgis.MessageLevel, kind: str, text: str) -> None:
        line = redact(text)
        with self._lock:
            self._lines.append(f"{kind}: {line}")
        QgsMessageLog.logMessage(line, TAG, level=level, notifyUser=False)

    def info(self, text: str) -> None:
        """An ordinary line."""
        self._say(Qgis.MessageLevel.Info, "info", text)

    def warning(self, text: str) -> None:
        """Something the plugin worked around (a missing word, a retry)."""
        self._say(Qgis.MessageLevel.Warning, "warning", text)

    def error(self, text: str, *, request_id: str = "") -> None:
        """A failure, with the server's request id when there is one."""
        self._say(Qgis.MessageLevel.Critical, "error", f"{text} [request {request_id}]" if request_id else text)

    def lines(self) -> list[str]:
        """The last :data:`KEEP` lines, already redacted."""
        with self._lock:
            return list(self._lines)
