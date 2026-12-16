# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The viewer kinds' widget (``viewer``, ``level_rasters``; ``editing.viewer``): which of the step's rasters is shown
over the sheet (or none), each named by the server's words for the pick's choice where it is one (the polygons'
levels), else by its own name; and whether the block's vectors are shown over it."""

from __future__ import annotations

from typing import Any

from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.words import Words
from ..editing.viewer import RasterViewer

__all__ = ["RastersWidget"]


class RastersWidget(QWidget):
    """The viewer's widget (the module docstring)."""

    def __init__(self, editor: RasterViewer, words: Words, iface: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(parent)
        self.editor, self.words, self.iface, self.block = editor, words, iface, editor.block
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(QLabel(words.t("plugin.ed.view.raster")))
        self.combo = QComboBox()
        self.combo.activated.connect(lambda _i: self.editor.show(self.combo.currentData()))
        row.addWidget(self.combo, 1)
        layout.addLayout(row)
        self.vectors = QCheckBox(words.t("plugin.ed.view.vectors"))
        self.vectors.toggled.connect(lambda on: self.editor.set_vectors(on))
        layout.addWidget(self.vectors)
        self.sheet: Any = None
        editor.changed.connect(self.refresh)
        self.refresh()

    def _label(self, view: str) -> str:
        """A raster's name: the step's pick's word for its choice (``labels:caspar`` -> its level's name), the
        block's word for its kind of raster, else the plugin's "the result"."""
        name, _, arg = view.rpartition(":")[0].partition(":")
        pick, step, block = self.editor.pick_name, self.editor.step, self.block
        if arg:
            keys = ([f"{block}.{step}.pick.{pick}.{arg}"] if pick else []) + [f"{block}.flip.raster"]
            return self.words.first(*keys, default=arg)
        return self.words.first(f"{block}.layer.{name}", default=self.words.t("plugin.ed.view.result"))

    def refresh(self) -> None:
        """The rasters as the session holds them, the one shown selected."""
        views = self.editor.rasters()
        shown = self.editor.shown()
        self.combo.blockSignals(True)
        self.combo.clear()
        self.combo.addItem(self.words.t("plugin.ed.view.none"), None)
        for view in views:
            self.combo.addItem(self._label(view), view)
        at = self.combo.findData(shown) if shown is not None else 0
        self.combo.setCurrentIndex(max(0, at))
        self.combo.blockSignals(False)
        self.combo.setEnabled(bool(views))
        self.vectors.blockSignals(True)
        self.vectors.setChecked(self.editor.vectors())
        self.vectors.blockSignals(False)
        self.vectors.setVisible(self.editor.kind == "level_rasters")
