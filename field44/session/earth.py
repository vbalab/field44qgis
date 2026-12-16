# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The Earth view of an open map (C4.7, fork F2: the Earth is for looking, editing stays in Sheet view): the project in
Web Mercator over QGIS's own OpenStreetMap basemap, each panel's registered GeoTIFF, the control points' reference and
predicted places with the line between them (labelled with its residual), and, once the georeferencing is confirmed,
the confirmed layers of every block from the download's GeoPackage, where the download puts them.

**Entering** keeps the project's pixel system and hides the map's own group (the sheet and the blocks' pixel layers:
another system's numbers), sets EPSG:3857 and adds one group of its own; **leaving** removes that group, shows the
map's group again and puts Sheet view back (``layers.crs.enter_sheet_view``). The registered GeoTIFFs are read once per
result through the result's artifact route (a download each: C7.2's budget is per file, not per tile), into the map's
working folder; the confirmed layers are the download's ``.gpkg`` (``GET .../download?formats=gpkg&container=none``:
fingerprinted, in the export ledger, as every download).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsLayerTreeGroup,
    QgsLineSymbol,
    QgsMapLayer,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsRasterLayer,
    QgsSingleSymbolRenderer,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import QObject, pyqtSignal

from ..core import features as feats
from ..core import mapdata
from ..core import points as pt
from ..geoved_client import new_key
from ..layers.crs import enter_sheet_view
from ..layers.factory import gpkg_layers
from ..net.tasks import ApiTask

__all__ = ["OSM_SOURCE", "EarthView"]

#: QGIS's own OpenStreetMap basemap (an XYZ source; not the server's).
OSM_SOURCE = "type=xyz&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png&zmax=19&zmin=0"
#: The pairs' inks: the reference places, the predicted places, the lines between them.
_INKS = {"reference": "#1f78b4", "predicted": "#e31a1c", "links": "#636363"}


class EarthView(QObject):
    """The Earth view of one open map (the module docstring).

    Args:
        session: The map session (its project, group, api, tasks, words and working folder).
    """

    #: Entered, left, or its layers moved.
    changed = pyqtSignal()

    def __init__(self, session: Any) -> None:  # noqa: ANN401 - a MapSession
        super().__init__()
        self.session = session
        self.group: QgsLayerTreeGroup | None = None
        self.layers: dict[str, QgsMapLayer] = {}
        self._was: tuple[Any, str] | None = None

    @property
    def active(self) -> bool:
        """The project shows the Earth now."""
        return self.group is not None

    # ---- entering and leaving -----------------------------------------------------------------------------------------

    def enter(self, view: Mapping[str, Any], rows: Sequence[pt.Point]) -> None:
        """Show the Earth (the module docstring): the basemap, the registered panels of the block's ``view``, the
        pairs ``rows``."""
        s = self.session
        project = s.project
        if self.group is None:
            self._was = (project.crs(), project.ellipsoid())
            if s.group is not None:
                s.group.setItemVisibilityChecked(False)
            project.setCrs(QgsCoordinateReferenceSystem(pt.MERCATOR))
            project.setEllipsoid("EPSG:7030")
            words = s.words()
            self.group = project.layerTreeRoot().insertGroup(0, f"{s.name} · {words.t('georeferencing.view.geo')}")
            basemap = QgsRasterLayer(OSM_SOURCE, words.t("georeferencing.osm"), "wms")
            self._add("basemap", basemap, top=False)
        self.show_points(rows)
        self.show_panels(view)
        self.changed.emit()

    def leave(self) -> None:
        """Back to Sheet view: the Earth's layers out, the map's group shown, the pixel system again."""
        s = self.session
        project = s.project
        for layer in self.layers.values():
            if project.mapLayer(layer.id()) is not None:
                project.removeMapLayer(layer.id())
        self.layers = {}
        group = self.group
        self.group = None
        if group is not None and group.parent() is not None:
            group.parent().removeChildNode(group)
        if s.group is not None:
            s.group.setItemVisibilityChecked(True)
        if self._was is not None:
            enter_sheet_view(project)
            self._was = None
        self.changed.emit()

    def _add(self, name: str, layer: QgsMapLayer, *, top: bool = True) -> None:
        """``layer`` into the Earth's group under ``name`` (in place of the one there): at the top, else just over the
        basemap (which stays the bottom)."""
        project = self.session.project
        old = self.layers.pop(name, None)
        if old is not None and project.mapLayer(old.id()) is not None:
            project.removeMapLayer(old.id())
        project.addMapLayer(layer, False)
        if self.group is not None:
            if top:
                self.group.insertLayer(0, layer)
            else:
                basemap = self.layers.get("basemap")
                node = None if basemap is None else self.group.findLayer(basemap.id())
                at = self.group.children().index(node) if node is not None else len(self.group.children())
                self.group.insertLayer(at, layer)
        self.layers[name] = layer

    # ---- what it shows ------------------------------------------------------------------------------------------------

    def show_points(self, rows: Sequence[pt.Point]) -> None:
        """The pairs on the Earth (reference circles, predicted crosses, the lines between with their residuals)."""
        if self.group is None:
            return
        s = self.session
        where = s.dir / "earth"
        for name, collection in pt.earth_layers(rows).items():
            path = feats.write(collection, where / f"{name}.{new_key()[:8]}.geojson")
            layer = QgsVectorLayer(str(path), f"{s.words().t('georeferencing.observations')} · {name}", "ogr")
            layer.setCrs(QgsCoordinateReferenceSystem(pt.MERCATOR))
            layer.setReadOnly(True)
            _style(layer, name)
            self._add(f"points:{name}", layer)

    def show_panels(self, view: Mapping[str, Any]) -> None:
        """Each panel's registered GeoTIFF, read once per result into the working folder (a task)."""
        s = self.session
        api, map_id = s.api, s.map_id
        wanted = pt.registered(view, map_id)
        missing = [w for w in wanted if f"panel:{w[0]}:{w[1]}" not in self.layers]
        if not missing:
            return
        where = s.dir / "earth"

        def run(_task: ApiTask) -> list[tuple[str, str, str]]:
            out = []
            for panel_id, key, artifact in missing:
                target = where / key[:16] / f"{panel_id}.tif"
                if not target.is_file():
                    content = api.maps_georeferencing_file(map_id, key, artifact, timeout=900.0)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    part = target.with_name(target.name + ".part")
                    part.write_bytes(bytes(content))
                    part.replace(target)
                out.append((panel_id, key, str(target)))
            return out

        def read(found: Any) -> None:  # noqa: ANN401 - run's
            if self.group is None or s.closed:
                return
            for name in [n for n in self.layers if n.startswith("panel:")]:  # an older result's panels leave
                if not any(name == f"panel:{p}:{k}" for p, k, _ in found):
                    s.project.removeMapLayer(self.layers.pop(name).id())
            for panel_id, key, path in found:
                layer = QgsRasterLayer(path, f"{s.words().t('georeferencing.layer')} · {panel_id}", "gdal")
                self._add(f"panel:{panel_id}:{key}", layer, top=False)  # under the pairs, over the basemap
            self.changed.emit()

        s.tasks.start("field44: the registered panels", run, done=read, failed=s.failed.emit)

    def add_confirmed(self, done: Callable[[list[QgsVectorLayer]], None] | None = None) -> None:
        """The confirmed layers of every block on the Earth: the download's ``.gpkg`` (built when needed), its tables
        in their own system; nothing while the georeferencing is not confirmed (the download stays in pixels)."""
        s = self.session
        if str(((s.frame or {}).get("earth") or {}).get("state")) != "confirmed" or self.group is None:
            return
        api, map_id = s.api, s.map_id
        where = s.dir / "earth" / "confirmed"

        def run(task: ApiTask) -> str:
            mapdata.build_export(api, map_id, ["gpkg"], cancelled=task.isCanceled)
            content = api.maps_download(map_id, query={"formats": ["gpkg"], "container": "none"}, timeout=900.0)
            where.mkdir(parents=True, exist_ok=True)
            target = where / f"{map_id}.{new_key()[:8]}.gpkg"
            target.write_bytes(bytes(content))
            return str(target)

        def read(path: Any) -> None:  # noqa: ANN401 - run's
            if self.group is None or s.closed:
                return
            added = gpkg_layers(Path(path), pixel=False)
            for layer in added:
                self._add(f"confirmed:{layer.name()}", layer)
            self.changed.emit()
            if done is not None:
                done(added)

        s.tasks.start("field44: the confirmed layers", run, done=read, failed=s.failed.emit)


def _style(layer: QgsVectorLayer, name: str) -> None:
    ink = _INKS.get(name, "#525252")
    if name == "links":
        symbol: Any = QgsLineSymbol.createSimple({"color": ink, "width": "0.4", "line_style": "dash"})
        label = QgsPalLayerSettings()
        label.fieldName = "if(\"residual_m\" IS NULL, '', format_number(\"residual_m\", 1) || ' m')"
        label.isExpression = True
        label.enabled = True
        layer.setLabeling(QgsVectorLayerSimpleLabeling(label))
        layer.setLabelsEnabled(True)
    else:
        shape = "circle" if name == "reference" else "cross2"
        symbol = QgsMarkerSymbol.createSimple({"name": shape, "color": ink, "outline_color": ink, "size": "3"})
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
