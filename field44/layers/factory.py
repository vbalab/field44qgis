# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""Making layers (the load-bearing lines of the prototype's decision 3): the sheet as a raster (streamed or a local
file), a block's feature layer as a read-only vector layer from the GeoJSON file a task wrote, and the download's
GeoPackage tables. Every pixel-frame layer is made with ``skipCrsValidation`` and given the pixel system before it
enters the project; a GeoPackage table on the Earth keeps its own system.

Styles are by the server's roles where a layer declares them (``layers.styles``); else plain and by geometry: polygons
are outlines only, so the sheet shows through; lines and points are one ink per layer.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from qgis.core import (
    Qgis,
    QgsDataProvider,
    QgsFillSymbol,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsProviderRegistry,
    QgsRasterLayer,
    QgsSingleSymbolRenderer,
    QgsVectorLayer,
)

from .crs import set_pixel
from .styles import style_layer

__all__ = ["INKS", "gpkg_layers", "raster_layer", "swap_raster", "vector_layer"]

#: The inks feature layers take in turn (CSS colours), so neighbouring layers differ.
INKS = ("#d7301f", "#2171b5", "#238b45", "#6a51a3", "#d94801", "#e7298a", "#525252")


def raster_layer(source: str, name: str) -> QgsRasterLayer:
    """The raster at ``source`` (a ``/vsicurl`` source or a file) in the pixel system."""
    options = QgsRasterLayer.LayerOptions()
    options.skipCrsValidation = True
    layer = QgsRasterLayer(source, name, "gdal", options)
    set_pixel(layer)
    return layer


def swap_raster(layer: QgsRasterLayer, source: str) -> None:
    """Point ``layer`` at a new source (a new grant's URL, the downloaded file), keeping its style and place; the pixel
    system set again (``setDataSource`` drops it)."""
    layer.setDataSource(source, layer.name(), "gdal", QgsDataProvider.ProviderOptions())
    set_pixel(layer)
    layer.triggerRepaint()


def _style(layer: QgsVectorLayer, ink: str) -> None:
    kind = layer.geometryType()
    if kind == Qgis.GeometryType.Polygon:
        symbol = QgsFillSymbol.createSimple({"color": "0,0,0,0", "outline_color": ink, "outline_width": "0.5"})
    elif kind == Qgis.GeometryType.Line:
        symbol = QgsLineSymbol.createSimple({"color": ink, "width": "0.6"})
    elif kind == Qgis.GeometryType.Point:
        symbol = QgsMarkerSymbol.createSimple({"color": ink, "size": "2.4", "outline_color": "white"})
    else:
        return
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))


def vector_layer(
    path: Path, name: str, *, ink: str = INKS[0], style: Mapping[str, Any] | None = None
) -> QgsVectorLayer:
    """The GeoJSON file at ``path`` as a read-only layer in the pixel system, styled by its roles when the catalogue
    declares them (``layers.styles``), else by its geometry."""
    options = QgsVectorLayer.LayerOptions()
    options.skipCrsValidation = True
    layer = QgsVectorLayer(str(path), name, "ogr", options)
    set_pixel(layer)
    layer.setReadOnly(True)
    if not style_layer(layer, style):
        _style(layer, ink)
    return layer


def gpkg_layers(path: Path, *, pixel: bool) -> list[QgsVectorLayer]:
    """Every table of the GeoPackage at ``path`` as a layer: in the pixel system when the map is not on the Earth
    (``pixel``: the server's word, its frame's ``earth.state``), else in the file's own system. The file's own word is
    not trusted for that: its undefined system (srs_id -1) reads as invalid on some builds and as a valid "Undefined
    Cartesian" system on others (QGIS 3.40), which QGIS would then try to transform into the pixel system and fail."""
    out: list[QgsVectorLayer] = []
    for i, sub in enumerate(QgsProviderRegistry.instance().querySublayers(str(path))):
        options = QgsVectorLayer.LayerOptions()
        options.skipCrsValidation = True
        layer = QgsVectorLayer(sub.uri(), sub.name(), "ogr", options)
        if not layer.isValid():
            continue
        if pixel:
            set_pixel(layer)
        _style(layer, INKS[i % len(INKS)])
        out.append(layer)
    return out
