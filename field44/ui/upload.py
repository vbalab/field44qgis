# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""A sheet's upload from QGIS (fork F8, accepted 2026-12-15): one raster image or one-page PDF, into the library's root
or one of its folders (``GET /api/v1/folders``), sent once under its own ``Idempotency-Key`` (a retry is never a second
map). The server's answer is ``created`` or ``duplicate`` (the library had the same bytes: that map is the answer),
or the file is refused on its own line (size, pixels, the account's map limit), which is said as any error is."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from qgis.PyQt.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout, QWidget

from ..core.words import Words
from ..net.tasks import ApiTask, TaskRegistry

__all__ = ["FolderDialog", "FILE_FILTER", "upload"]

#: What the file dialog offers (the server decodes these; anything else it refuses with words).
FILE_FILTER = "Sheets (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.webp *.pdf);;All files (*)"


class FolderDialog(QDialog):
    """Asks where the sheet goes: the library's root or one of its folders.

    Args:
        words: The words.
        folders: ``GET /api/v1/folders``'s rows (``{folder_id, name, parent_id}``, the ids opaque text), parents first.
        parent: The parent widget.
    """

    def __init__(self, words: Words, folders: list[dict[str, Any]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(words.t("plugin.upload.title"))
        self.combo = QComboBox()
        self.combo.addItem(words.t("plugin.upload.root"), None)
        names = {str(f["folder_id"]): str(f.get("name") or "") for f in folders}
        parents = {str(f["folder_id"]): f.get("parent_id") for f in folders}

        def path(fid: str) -> str:
            parts, seen = [], set()
            at: Any = fid
            while at is not None and at in names and at not in seen:
                seen.add(at)
                parts.append(names[at])
                at = parents.get(at)
            return " / ".join(reversed(parts))

        for fid in names:
            self.combo.addItem(path(fid), fid)
        form = QFormLayout()
        form.addRow(QLabel(words.t("plugin.upload.folder")), self.combo)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def folder_id(self) -> str | None:
        """The folder chosen, its id (None: the root)."""
        data = self.combo.currentData()
        return None if data is None else str(data)


def upload(
    api: Any,  # noqa: ANN401 - the shared client
    tasks: TaskRegistry,
    path: Path,
    folder_id: str | None,
    *,
    done: Callable[[dict[str, Any]], None],
    failed: Callable[[BaseException], None],
) -> ApiTask:
    """Upload the sheet at ``path`` into ``folder_id`` in a task; ``done`` with its result ``{name, state, map}``."""

    def run(_task: ApiTask) -> dict[str, Any]:
        result: dict[str, Any] = api.upload(path, folder_id=folder_id)
        return result

    return tasks.start(f"field44: upload {path.name}", run, done=done, failed=failed)
