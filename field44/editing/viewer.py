# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The viewer kinds (``viewer``, ``level_rasters``; C4.1, C4.4 Stages 1-3): a step's result rasters shown over the
sheet one at a time, and the block's vectors over them or not. They edit nothing.

The rasters are the session's (``GET .../rasters``: a block's ``<name>:<block>``, streamed through grants): Restore's
restored picture, the polygons' level label maps and the clean-up's. A step with a pick (Stage 1's level) shows the
raster of the picked choice whenever the pick moves (``labels:<choice>``), unless the person chose another since; the
person may show any one, or none. The vectors toggle (the site's flip between the Stage 2 raster and the vectors)
shows or hides the block's line and polygon layers.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from qgis.PyQt.QtCore import QObject, pyqtSignal

__all__ = ["RasterViewer"]


class RasterViewer(QObject):
    """One viewer kind's state (the module docstring).

    Args:
        block: The block.
        step: The step that declares it (its pick, if it has one, chooses the raster).
        kind: ``viewer`` or ``level_rasters``.
        rasters: The block's result rasters now (view -> layer).
        vectors: The block's vector layers now.
        visible: Shows or hides a layer in the project's tree.
        is_visible: Whether a layer is shown.
    """

    #: The rasters, the one shown or the pick moved (the widget redraws).
    changed = pyqtSignal()

    def __init__(
        self,
        *,
        block: str,
        step: str,
        kind: str,
        rasters: Callable[[], Mapping[str, Any]],
        vectors: Callable[[], list[Any]],
        visible: Callable[[Any, bool], None],
        is_visible: Callable[[Any], bool],
    ) -> None:
        super().__init__()
        self.block, self.step, self.kind = block, step, kind
        self.name = f"{step}:{kind}"
        self.draft = ""
        self.layer: Any = None
        self.path: Any = None
        self.sync: Any = None
        self.closed = False
        self._rasters, self._vectors, self._visible, self._is_visible = rasters, vectors, visible, is_visible
        self._pick: str | None = None
        #: The person's own choice (a raster, or None: none), else False: the pick decides.
        self._chosen: str | None | bool = False
        #: The step's pick's name (its choices name the rasters), "" for none.
        self.pick_name = ""

    def layers(self) -> list[Any]:
        """A viewer holds no layer of its own (the rasters are the session's)."""
        return []

    def paths(self) -> list[Any]:
        """Nor a file."""
        return []

    def rasters(self) -> list[str]:
        """The block's raster views, in their order."""
        return list(self._rasters())

    def shown(self) -> str | None:
        """The raster shown now, or None."""
        found = self._rasters()
        return next((v for v, layer in found.items() if self._is_visible(layer)), None)

    def show(self, view: str | None, *, chosen: bool = True) -> None:
        """Show ``view`` alone of the block's rasters (None: none); ``chosen``: the person's choice (a moved pick no
        longer overrides it)."""
        for name, layer in self._rasters().items():
            self._visible(layer, name == view)
        if chosen:
            self._chosen = view
        self.changed.emit()

    def vectors(self) -> bool:
        """The block's vectors are shown."""
        layers = self._vectors()
        return bool(layers) and all(self._is_visible(x) for x in layers)

    def set_vectors(self, on: bool) -> None:
        """Show or hide the block's vectors."""
        for layer in self._vectors():
            self._visible(layer, on)
        self.changed.emit()

    def on_view(self, view: Mapping[str, Any]) -> None:
        """The block's newest view: a pick that moved shows its raster (the module docstring)."""
        step = next((s for s in view.get("steps") or () if (s or {}).get("id") == self.step), None) or {}
        picks = (step.get("picks") or {}).get("values") or {}
        self.pick_name = next(iter(picks), self.pick_name)
        value = next((str(v) for v in picks.values() if v is not None), None)
        if value is not None and value != self._pick:
            self._pick = value
            wanted = next((v for v in self._rasters() if v.split(":")[1:2] == [value]), None)
            if wanted is not None and self._chosen is False:
                self.show(wanted, chosen=False)
        self.changed.emit()

    def rasters_moved(self) -> None:
        """The session added or swapped a raster of the block: the pick's one shown if none is."""
        if self.shown() is None and self._chosen is False and self._pick is not None:
            wanted = next((v for v in self._rasters() if v.split(":")[1:2] == [self._pick]), None)
            if wanted is not None:
                self.show(wanted, chosen=False)
                return
        if self.shown() is None and self._chosen is False and self.kind == "viewer" and self._rasters():
            self.show(next(iter(self._rasters())), chosen=False)
            return
        self.changed.emit()

    def confirm_view(self, view: Mapping[str, Any]) -> dict[str, Any]:
        """``view`` as it is (a viewer holds no draft)."""
        return dict(view)

    def line(self) -> str:
        """No sync line."""
        return ""

    def close(self) -> None:
        """Nothing to stop."""
        self.closed = True
