# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The download (C4.8): the site's download, from QGIS. The formats ticked (all four at first), what is included,
outdated or left out and why (``ExportView.layers``), Build with its progress, Save to a folder, and Add to the
project: the ``.gpkg``'s tables as layers, in the pixel system for a map not on the Earth, else in their own system.

Every download is an export of the server's (its ledger, its marks): the plugin builds and fetches it exactly as the
site does and keeps nothing of it but the file the person asked for.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from qgis.core import QgsProject
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core import mapdata
from ..core.errors import describe
from ..core.words import Words
from ..layers.factory import gpkg_layers
from ..net.tasks import ApiTask, TaskRegistry

__all__ = ["DownloadDialog"]

#: The formats the site offers, in its order (the server's ``ExportView.formats`` decides which exist).
_FORMATS = ("gpkg", "tiff", "shp", "source")


class DownloadDialog(QDialog):
    """The download (the module docstring).

    Args:
        api: The signed-in client.
        tasks: Where the work runs.
        words: The words.
        map_id: The map.
        name: Its name (the zip's).
        work_dir: Where "Add to the project" keeps the file.
        project: The project.
        parent: The parent widget.
        on_earth: The map's georeferencing is confirmed (its frame's ``earth.state``): the ``.gpkg`` is on the Earth.
    """

    def __init__(
        self,
        api: Any,  # noqa: ANN401 - the shared client
        tasks: TaskRegistry,
        words: Words,
        map_id: str,
        name: str,
        work_dir: Path,
        project: QgsProject,
        parent: QWidget | None = None,
        *,
        on_earth: bool = False,
    ) -> None:
        super().__init__(parent)
        self.api, self.tasks, self.words = api, tasks, words
        self.map_id, self.name, self.work_dir, self.project = map_id, name, work_dir, project
        self.on_earth = on_earth
        self.setWindowTitle(words.t("plugin.download.title"))
        self.ticks: dict[str, QCheckBox] = {}
        row = QHBoxLayout()
        row.addWidget(QLabel(words.first("pages.dl.formats", default=words.t("plugin.download.formats"))))
        for f in _FORMATS:
            label = words.first(f"pages.dl.format_name.{f}", default=f.upper())
            box = QCheckBox(f"{label} ({words.first(f'pages.dl.format.{f}', default=f)})")
            box.setChecked(True)
            self.ticks[f] = box
            row.addWidget(box)
        self.layers = QListWidget()
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setVisible(False)
        self.build_button = QPushButton(words.t("plugin.download.build"))
        self.save_button = QPushButton(words.t("plugin.download.save"))
        self.add_button = QPushButton(words.t("plugin.download.add"))
        self.build_button.clicked.connect(lambda: self._build(then=None))
        self.save_button.clicked.connect(lambda: self._save())
        self.add_button.clicked.connect(lambda: self._add())
        buttons = QHBoxLayout()
        for b in (self.build_button, self.save_button, self.add_button):
            buttons.addWidget(b)
        layout = QVBoxLayout(self)
        layout.addLayout(row)
        layout.addWidget(QLabel(words.first("pages.dl.what", default="")))
        layout.addWidget(self.layers, 1)
        layout.addWidget(self.bar)
        layout.addWidget(self.state)
        layout.addLayout(buttons)
        self.added: list[str] = []
        self.saved: Path | None = None
        self._read()

    def formats(self) -> list[str]:
        """The formats ticked."""
        return [f for f, box in self.ticks.items() if box.isChecked()]

    def _busy(self, busy: bool) -> None:
        for b in (self.build_button, self.save_button, self.add_button):
            b.setEnabled(not busy)
        self.bar.setVisible(busy)

    def _fail(self, error: BaseException) -> None:
        self._busy(False)
        said = describe(error, self.words)
        self.state.setText("\n".join(x for x in (said.headline, said.detail, said.advice) if x))

    def _read(self) -> None:
        api, map_id = self.api, self.map_id
        self.tasks.start(
            "field44: the download's state", lambda _t: api.export_read(map_id), done=self._show, failed=self._fail
        )

    def _show(self, view: Any) -> None:  # noqa: ANN401 - an ExportView
        self.layers.clear()
        offered = set(view.get("formats") or _FORMATS)
        for f, box in self.ticks.items():
            box.setVisible(f in offered)
        for layer in view.get("layers") or ():
            if not isinstance(layer, Mapping):
                continue
            block = str(layer.get("block"))
            title = self.words.first(f"block.{block}", f"pages.dl.layer.{block}", default=block)
            state = str(layer.get("state"))
            word = self.words.t(f"plugin.download.{state}") if state in ("included", "outdated", "left_out") else state
            reason = layer.get("reason")
            why = self.words.first(f"pages.dl.reason.{reason}", default=str(reason)) if reason else ""
            self.layers.addItem(f"{title}: {word}" + (f" ({why})" if why else ""))

    def _build(self, *, then: Any) -> None:  # noqa: ANN401 - what to do with the built job
        formats = self.formats()
        if not formats:
            self.state.setText(self.words.first("pages.dl.none", default=""))
            return
        self._busy(True)
        api, map_id = self.api, self.map_id

        def run(task: ApiTask) -> dict[str, Any]:
            def progress(job: Mapping[str, Any]) -> None:
                task.setProgress(100.0 * float(job.get("fraction") or 0.0))

            return mapdata.build_export(api, map_id, formats, cancelled=task.isCanceled, progress=progress)

        def built(job: Any) -> None:  # noqa: ANN401 - a JobView
            self._busy(False)
            self.bar.setValue(1000)
            self._read()
            if then is not None:
                then(formats)

        self.tasks.start("field44: build the download", run, done=built, failed=self._fail)

    def _fetch(self, formats: list[str], dest: Path, after: Any) -> None:  # noqa: ANN401 - a callback
        api, map_id, name = self.api, self.map_id, self.name.replace(" ", "_")
        self._busy(True)

        def run(_task: ApiTask) -> str:
            return str(mapdata.fetch_export(api, map_id, formats, dest, name))

        def fetched(path: Any) -> None:  # noqa: ANN401 - run's
            self._busy(False)
            after(Path(str(path)))

        self.tasks.start("field44: fetch the download", run, done=fetched, failed=self._fail)

    def _save(self, *, folder: str | None = None) -> None:
        chosen = folder or QFileDialog.getExistingDirectory(self, self.words.t("plugin.download.save"))
        if not chosen:
            return

        def saved(path: Path) -> None:
            self.saved = path
            self.state.setText(self.words.t("plugin.download.saved", path=str(path)))

        self._build(then=lambda formats: self._fetch(formats, Path(chosen), saved))

    def _add(self) -> None:
        for f, box in self.ticks.items():
            box.setChecked(f == "gpkg")
        where = self.work_dir / self.map_id / "download"

        def unpacked(path: Path) -> None:
            gpkg = mapdata.gpkg_of(path, where)
            path.unlink(missing_ok=True)
            if gpkg is None:
                self.state.setText(self.words.first("pages.dl.none", default=""))
                return
            root = self.project.layerTreeRoot()
            group = root.insertGroup(0, f"{self.name} · gpkg")
            for layer in gpkg_layers(gpkg, pixel=not self.on_earth):
                self.project.addMapLayer(layer, False)
                group.addLayer(layer)
                self.added.append(layer.id())
            self.state.setText(self.words.t("plugin.download.saved", path=str(gpkg)))

        self._build(then=lambda formats: self._fetch(formats, where, unpacked))
