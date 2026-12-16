# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The sheet's pixel system and Sheet view (the prototype's decisions 2 and 3, ``2026-12-15-pixel-frame.md``).

ONE coordinate system object, made from :data:`PIXEL_WKT` (candidate A2: an engineering system whose unit QGIS reads as
a metre, so scales and rules by scale work; the plugin's own words say px), set on the project and on every pixel-frame
layer, so QGIS never transforms between them and never asks. The flip of y is in the coordinates (the server's plane,
``X = x, Y = -y``), never in the system. A layer is made with ``skipCrsValidation`` (else a person whose setting is
"Prompt for CRS" gets QGIS's dialog from the constructor) and given the system again after every ``setDataSource``
(which drops it). Entering Sheet view, the project's ellipsoid is none (measures in px); QGIS then warns once that no
transform exists between this system and EPSG:4326: :class:`BarFilter` drops that line, and only lines naming this
system.
"""

from __future__ import annotations

from typing import Any

from qgis.core import QgsCoordinateReferenceSystem, QgsMapLayer, QgsProject
from qgis.PyQt.QtCore import QTimer

__all__ = ["PIXEL_NAME", "PIXEL_WKT", "BarFilter", "enter_sheet_view", "pixel_crs", "set_pixel"]

#: The system's name (QGIS shows it, and the bar filter looks for it).
PIXEL_NAME = "field44 sheet pixels"
#: Candidate A2 of the prototype, word for word (its decision record).
PIXEL_WKT = (
    'ENGCRS["field44 sheet pixels",\n'
    '    EDATUM["Scanned sheet: top-left corner of pixel (0, 0); y = minus row"],\n'
    "    CS[Cartesian,2],\n"
    '        AXIS["x (column)",east,ORDER[1]],\n'
    '        AXIS["y (minus row)",north,ORDER[2]],\n'
    '        LENGTHUNIT["metre",1.0]]'
)

_CRS: list[QgsCoordinateReferenceSystem] = []


def pixel_crs() -> QgsCoordinateReferenceSystem:
    """The ONE pixel system object of this QGIS session (the module docstring).

    Raises:
        RuntimeError: QGIS did not take the definition (never seen on 3.40, 3.44, 4.4).
    """
    if not _CRS:
        crs = QgsCoordinateReferenceSystem.fromWkt(PIXEL_WKT)
        if not crs.isValid():
            raise RuntimeError("QGIS refused the sheet's pixel system")
        _CRS.append(crs)
    return _CRS[0]


def set_pixel(layer: QgsMapLayer) -> QgsMapLayer:
    """Give ``layer`` the pixel system (after it was made, and after every ``setDataSource``); ``layer``."""
    layer.setCrs(pixel_crs())
    return layer


def enter_sheet_view(project: QgsProject) -> None:
    """Put ``project`` in Sheet view: the pixel system, no ellipsoid (measures in px)."""
    project.setEllipsoid("NONE")
    project.setCrs(pixel_crs())


class BarFilter:
    """Drops QGIS's message-bar lines "No transform available between field44 sheet pixels and …" for a few seconds
    after Sheet view is entered (the module docstring). Any other line stays.

    Args:
        bar: ``iface.messageBar()``.
        seconds: How long it watches.
    """

    def __init__(self, bar: Any, *, seconds: float = 5.0) -> None:  # noqa: ANN401 - QgsMessageBar
        self.bar = bar
        self.dropped: list[str] = []
        self._timer = QTimer()
        self._timer.timeout.connect(self._poll)
        self._timer.start(100)
        bar.widgetAdded.connect(self._on)
        QTimer.singleShot(int(seconds * 1000), self.close)

    def _poll(self) -> None:
        for item in list(self.bar.items()):
            self._on(item)

    def _on(self, item: Any) -> None:  # noqa: ANN401 - a QgsMessageBarItem
        text = ""
        for attr in ("title", "text"):
            try:
                text += (getattr(item, attr)() or "") + " "
            except (AttributeError, RuntimeError):
                pass
        if "No transform available" in text and PIXEL_NAME in text:
            self.dropped.append(text.strip()[:160])
            self.bar.popWidget(item)

    def close(self) -> None:
        """Stop watching."""
        if self._timer.isActive():
            self._timer.stop()
            try:
                self.bar.widgetAdded.disconnect(self._on)
            except (TypeError, RuntimeError):
                pass
