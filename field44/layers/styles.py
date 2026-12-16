# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""Layer styles by the server's style roles (C3.1's ``roles``; each feature's ``role`` property, the catalogue's
``style`` per feature layer): one ink per role, the same on every block that declares it, so the plugin names no
block.

The review lines (C4.5): accepted and drawn in the accepted ink, suggestions in the suggestion ink, dashed when
reshaped, a rejected line drawn only while selected (its own ink is transparent; QGIS draws a selected feature in the
selection colour). The faults' nodes: ends as rings, junctions as squares, near misses in orange. A layer of points
with a down-dip azimuth (``azimuth_deg``) is drawn as strike-and-dip signs (C4.6): the strike line across the dip
direction and a short tick toward it, turned by the plain field ``azimuth_deg`` (QGIS's Rotate Point Symbols tool
writes it), sized in the sheet's pixels, labelled with the dip, reviewed and not reviewed in two inks. Any other role
gets a plain ink of the layer's geometry.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from qgis.core import (
    Qgis,
    QgsCategorizedSymbolRenderer,
    QgsFillSymbol,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsProperty,
    QgsRendererCategory,
    QgsSimpleMarkerSymbolLayer,
    QgsSymbol,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import QPointF

__all__ = ["AZIMUTH", "SIGN_PX", "role_renderer", "style_layer"]

#: The field that turns a strike-and-dip sign (the server's ``azimuth_deg``: clockwise from image-up).
AZIMUTH = "azimuth_deg"
#: A strike-and-dip sign's length, sheet px (twice the strike model's symbol radius at the corpus scale).
SIGN_PX = 36.0
_ACCEPTED, _SUGGESTED, _NODE, _NEAR = "#d7301f", "#1f78b4", "#252525", "#ff7f00"
_REVIEWED, _UNREVIEWED, _RESULT = "#1a9850", "#d73027", "#737373"
#: The lines' roles: (ink, width mm, pen style).
_LINES = {
    "accepted": (_ACCEPTED, "0.8", "solid"),
    "drawn": (_ACCEPTED, "0.8", "solid"),
    "suggestion": (_SUGGESTED, "0.6", "solid"),
    "reshaped": (_SUGGESTED, "0.6", "dash"),
    "rejected": ("0,0,0,0", "0.6", "solid"),
}
#: The nodes' roles: (marker shape, fill, stroke).
_NODES = {
    "junction": ("square", _NODE, "white"),
    "endpoint": ("circle", "0,0,0,0", _NODE),
    "near": ("circle", _NEAR, _NEAR),
}
#: Inks the other roles take in turn.
_INKS = ("#2171b5", "#238b45", "#6a51a3", "#d94801", "#e7298a", "#525252", "#d7301f")


def _sign(ink: str) -> QgsMarkerSymbol:
    """A strike-and-dip sign in ``ink`` (the module docstring), turned by :data:`AZIMUTH`."""
    strike = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Line, SIGN_PX)
    strike.setAngle(90.0)
    tick = QgsSimpleMarkerSymbolLayer(Qgis.MarkerShape.Line, SIGN_PX / 3.0)
    tick.setOffset(QPointF(0.0, -SIGN_PX / 6.0))
    symbol = QgsMarkerSymbol()
    symbol.deleteSymbolLayer(0)
    for part in (strike, tick):
        part.setStrokeColor(_color(ink))
        part.setStrokeWidth(0.5)
        part.setSizeUnit(Qgis.RenderUnit.MapUnits)
        part.setOffsetUnit(Qgis.RenderUnit.MapUnits)
        symbol.appendSymbolLayer(part)
    symbol.setDataDefinedAngle(QgsProperty.fromField(AZIMUTH))
    return symbol


def _color(text: str) -> Any:  # noqa: ANN401 - a QColor
    from qgis.PyQt.QtGui import QColor  # noqa: PLC0415

    if "," in text:
        return QColor(*(int(x) for x in text.split(",")))
    return QColor(text)


def _symbol(geometry: Any, role: str, i: int, *, signs: bool) -> QgsSymbol:  # noqa: ANN401 - Qgis.GeometryType
    if geometry == Qgis.GeometryType.Line:
        ink, width, pen = _LINES.get(role, (_INKS[i % len(_INKS)], "0.6", "solid"))
        return QgsLineSymbol.createSimple({"color": ink, "width": width, "line_style": pen})
    if geometry == Qgis.GeometryType.Point:
        if signs:
            return _sign({"reviewed": _REVIEWED, "unreviewed": _UNREVIEWED}.get(role, _RESULT))
        shape, fill, stroke = _NODES.get(role, ("circle", _INKS[i % len(_INKS)], "white"))
        return QgsMarkerSymbol.createSimple({"name": shape, "color": fill, "outline_color": stroke, "size": "2.6",
                                             "outline_width": "0.5"})  # fmt: skip
    ink = _INKS[i % len(_INKS)]
    return QgsFillSymbol.createSimple({"color": "0,0,0,0", "outline_color": ink, "outline_width": "0.5"})


def role_renderer(layer: QgsVectorLayer, style: Mapping[str, Any]) -> QgsCategorizedSymbolRenderer | None:
    """A renderer by the ``role`` field for a layer whose catalogue entry has ``style`` (its ``roles``), or None."""
    roles = [str(r) for r in style.get("roles") or ()]
    default = style.get("default")
    if default and default not in roles:
        roles.append(str(default))
    if not roles or layer.fields().indexOf("role") < 0:
        return None
    signs = layer.fields().indexOf(AZIMUTH) >= 0
    kind = layer.geometryType()
    categories = [QgsRendererCategory(role, _symbol(kind, role, i, signs=signs), role) for i, role in enumerate(roles)]
    return QgsCategorizedSymbolRenderer("role", categories)


def style_layer(layer: QgsVectorLayer, style: Mapping[str, Any] | None) -> bool:
    """Style ``layer`` by its roles (and label a strike-and-dip sign with its dip); False when it declares none."""
    renderer = role_renderer(layer, style or {})
    if renderer is None:
        return False
    layer.setRenderer(renderer)
    if layer.fields().indexOf(AZIMUTH) >= 0 and layer.fields().indexOf("dip_deg") >= 0:
        label = QgsPalLayerSettings()
        label.fieldName = 'if("dip_deg" IS NULL, \'\', to_string(round("dip_deg")))'
        label.isExpression = True
        label.enabled = True
        layer.setLabeling(QgsVectorLayerSimpleLabeling(label))
        layer.setLabelsEnabled(True)
    return True
