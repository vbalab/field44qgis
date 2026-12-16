# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The plugin's map tools beside QGIS's own.

The review lines' two (C4.5): **Split** (a click on a line cuts it there: the op ``split {id, x, y}``) and **Join** (a
click on one line, then another: ``join {a, b}``, their closest ends joined by the server). A click takes the line
nearest it within :data:`PICK_PX` screen pixels (a rejected line is never taken: the server refuses to cut or join
one), the point snapped as the person's snapping says.

The shapes an op takes (C4.2, C4.4): :class:`CaptureTool` draws a line (the polygons' Slice) or a ring (the map frame's
Add and Remove area, the polygons' Cut) corner by corner: a click adds a corner (snapped), Backspace takes the last
back, Enter, a right click or a double click finishes it, Esc drops it. Every point travels in the plane at 0.01, as
every op field with a geometry does (the server turns it into the sheet's).

The legend's two (C4.3): :class:`RectangleTool` drags out a box (a legend area, a symbol, a description, a new entry's
symbol cut from a picture): pressed at one corner, released at the other, its plane bounds ``[X0, Y0, X1, Y1]`` to its
callback (the server rounds a box outward to whole pixels); :class:`PickTool` takes the feature of a layer under a click
(the Link tool's description), the topmost (smallest) one when boxes nest."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from qgis.core import Qgis, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsRectangle
from qgis.gui import QgsMapToolEmitPoint, QgsRubberBand
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor

from ..compat import is_null
from ..layers.workcopy import SID

__all__ = ["PICK_PX", "CaptureTool", "LineTool", "PickTool", "RectangleTool", "feature_at", "nearest_line"]

#: How far from a line a click takes it, screen px (the server's line snap is 8).
PICK_PX = 8.0


def nearest_line(layer: Any, point: QgsPointXY, tolerance: float) -> int | None:  # noqa: ANN401 - a QgsVectorLayer
    """The server id of the line of ``layer`` nearest ``point`` within ``tolerance`` map units (a rejected one never),
    or None."""
    box = QgsRectangle(point.x() - tolerance, point.y() - tolerance, point.x() + tolerance, point.y() + tolerance)
    here = QgsGeometry.fromPointXY(point)
    best: tuple[float, int] | None = None
    for f in layer.getFeatures(QgsFeatureRequest().setFilterRect(box)):
        sid, role = f.attribute(SID), f.attribute("role") if f.fields().indexOf("role") >= 0 else None
        if is_null(sid) or role == "rejected":
            continue
        d = f.geometry().distance(here)
        if d <= tolerance and (best is None or d < best[0]):
            best = (d, int(sid))
    return None if best is None else best[1]


class LineTool(QgsMapToolEmitPoint):
    """Split (one click) or Join (two clicks) on the editor's layer (the module docstring).

    Args:
        canvas: The map canvas.
        layer: The editor's layer.
        clicks: 1 (Split) or 2 (Join).
        done: Called with the lines taken and the last click's point (``x``, ``y`` in the plane).
    """

    #: A click took no line (the dock says so).
    missed = pyqtSignal()

    def __init__(
        self,
        canvas: Any,  # noqa: ANN401 - a QgsMapCanvas
        layer: Any,  # noqa: ANN401 - a QgsVectorLayer
        clicks: int,
        done: Callable[[list[int], float, float], None],
    ) -> None:
        super().__init__(canvas)
        self.layer, self.clicks, self.done = layer, clicks, done
        self.taken: list[int] = []

    def pick(self, point: QgsPointXY) -> None:
        """A click at ``point`` (map units): take the nearest line; with enough taken, call ``done``."""
        snapped = self.canvas().snappingUtils().snapToMap(point)
        if snapped.isValid():
            point = snapped.point()
        sid = nearest_line(self.layer, point, PICK_PX * self.canvas().mapUnitsPerPixel())
        if sid is None or sid in self.taken:
            self.missed.emit()
            return
        self.taken.append(sid)
        if len(self.taken) >= self.clicks:
            taken, self.taken = self.taken, []
            self.done(taken, round(point.x(), 2) + 0.0, round(point.y(), 2) + 0.0)

    def canvasReleaseEvent(self, event: Any) -> None:  # noqa: ANN401, N802 - QGIS's
        """A click."""
        self.pick(self.toMapCoordinates(event.pos()))

    def deactivate(self) -> None:
        """The tool left: a half-made join is forgotten."""
        self.taken = []
        super().deactivate()


class CaptureTool(QgsMapToolEmitPoint):
    """A line or a ring drawn corner by corner (the module docstring).

    Args:
        canvas: The map canvas.
        ring: A ring (at least 3 corners) rather than a line (at least 2).
        done: Called with the corners in the plane (``[[x, y], ...]``, 0.01) when the shape is finished.
    """

    #: A shape was finished with too few corners (the dock says so).
    short = pyqtSignal()

    def __init__(self, canvas: Any, *, ring: bool, done: Callable[[list[list[float]]], None]) -> None:  # noqa: ANN401
        super().__init__(canvas)
        self.ring, self.done = ring, done
        self.points: list[QgsPointXY] = []
        kind = Qgis.GeometryType.Polygon if ring else Qgis.GeometryType.Line
        self.band = QgsRubberBand(canvas, kind)
        self.band.setColor(QColor(255, 0, 140, 160))
        self.band.setFillColor(QColor(255, 0, 140, 40))
        self.band.setWidth(2)

    @property
    def least(self) -> int:
        """How many corners a finished shape needs."""
        return 3 if self.ring else 2

    def add_point(self, point: QgsPointXY) -> None:
        """A corner at ``point`` (map units), snapped as the person's snapping says."""
        snapped = self.canvas().snappingUtils().snapToMap(point)
        self.points.append(snapped.point() if snapped.isValid() else QgsPointXY(point))
        self._draw()

    def undo_point(self) -> None:
        """The last corner taken back."""
        if self.points:
            self.points.pop()
            self._draw()

    def finish(self) -> None:
        """Finish the shape: ``done`` with its corners, or ``short`` with too few; the tool is ready for the next."""
        points, self.points = self.points, []
        self._draw()
        if len(points) < self.least:
            self.short.emit()
            return
        self.done([[round(p.x(), 2) + 0.0, round(p.y(), 2) + 0.0] for p in points])

    def cancel(self) -> None:
        """Drop the shape being drawn."""
        self.points = []
        self._draw()

    def _draw(self) -> None:
        kind = Qgis.GeometryType.Polygon if self.ring else Qgis.GeometryType.Line
        self.band.reset(kind)
        for i, p in enumerate(self.points):
            self.band.addPoint(p, i == len(self.points) - 1)

    def canvasReleaseEvent(self, event: Any) -> None:  # noqa: ANN401, N802 - QGIS's
        """A left click adds a corner; a right click finishes."""
        if event.button() == Qt.MouseButton.RightButton:
            self.finish()
        else:
            self.add_point(self.toMapCoordinates(event.pos()))

    def canvasDoubleClickEvent(self, event: Any) -> None:  # noqa: ANN401, N802 - QGIS's
        """A double click finishes (its second click's corner is the first's again: dropped)."""
        if len(self.points) >= 2 and self.points[-1] == self.points[-2]:
            self.points.pop()
        self.finish()

    def keyPressEvent(self, event: Any) -> None:  # noqa: ANN401, N802 - QGIS's
        """Enter finishes, Esc drops, Backspace takes the last corner back."""
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish()
        elif key == Qt.Key.Key_Escape:
            self.cancel()
        elif key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self.undo_point()
        else:
            super().keyPressEvent(event)

    def deactivate(self) -> None:
        """The tool left: the shape being drawn is dropped."""
        self.cancel()
        super().deactivate()


def feature_at(layer: Any, point: QgsPointXY, tolerance: float) -> int | None:  # noqa: ANN401 - a QgsVectorLayer
    """The server id of the feature of ``layer`` under ``point`` (within ``tolerance`` map units of it), the smallest
    when several hold it (a box inside a box), or None."""
    box = QgsRectangle(point.x() - tolerance, point.y() - tolerance, point.x() + tolerance, point.y() + tolerance)
    here = QgsGeometry.fromPointXY(point)
    best: tuple[float, int] | None = None
    for f in layer.getFeatures(QgsFeatureRequest().setFilterRect(box)):
        sid = f.attribute(SID)
        if is_null(sid) or f.geometry().distance(here) > tolerance:
            continue
        size = f.geometry().area()
        if best is None or size < best[0]:
            best = (size, int(sid))
    return None if best is None else best[1]


class PickTool(QgsMapToolEmitPoint):
    """A click takes the feature of ``layer`` under it (:func:`feature_at`, within :data:`PICK_PX` screen px).

    Args:
        canvas: The map canvas.
        layer: The layer whose features it takes.
        done: Called with the feature's server id.
    """

    #: A click took nothing.
    missed = pyqtSignal()

    def __init__(self, canvas: Any, layer: Any, done: Callable[[int], Any]) -> None:  # noqa: ANN401
        super().__init__(canvas)
        self.layer, self.done = layer, done

    def pick(self, point: QgsPointXY) -> int | None:
        """A click at ``point`` (map units): the feature taken (``done`` called), or None (``missed``)."""
        sid = feature_at(self.layer, point, PICK_PX * self.canvas().mapUnitsPerPixel())
        if sid is None:
            self.missed.emit()
            return None
        self.done(sid)
        return sid

    def canvasReleaseEvent(self, event: Any) -> None:  # noqa: ANN401, N802 - QGIS's
        """A click."""
        self.pick(self.toMapCoordinates(event.pos()))


class RectangleTool(QgsMapToolEmitPoint):
    """A box dragged out on the canvas (the module docstring).

    Args:
        canvas: The map canvas.
        done: Called with the box's plane bounds ``[X0, Y0, X1, Y1]`` (low to high, 0.01).
    """

    #: A box of no area (a click without a drag).
    short = pyqtSignal()

    def __init__(self, canvas: Any, done: Callable[[list[float]], Any]) -> None:  # noqa: ANN401 - a QgsMapCanvas
        super().__init__(canvas)
        self.done = done
        self.start: QgsPointXY | None = None
        self.band = QgsRubberBand(canvas, Qgis.GeometryType.Polygon)
        self.band.setColor(QColor(255, 0, 140, 160))
        self.band.setFillColor(QColor(255, 0, 140, 40))
        self.band.setWidth(2)

    def box(self, a: QgsPointXY, b: QgsPointXY) -> list[float] | None:
        """The box between two corners (``done`` called), or None for one of no area (``short``)."""
        self.band.reset(Qgis.GeometryType.Polygon)
        x0, x1 = sorted((round(a.x(), 2) + 0.0, round(b.x(), 2) + 0.0))
        y0, y1 = sorted((round(a.y(), 2) + 0.0, round(b.y(), 2) + 0.0))
        if x1 - x0 <= 0 or y1 - y0 <= 0:
            self.short.emit()
            return None
        bounds = [x0, y0, x1, y1]
        self.done(bounds)
        return bounds

    def canvasPressEvent(self, event: Any) -> None:  # noqa: ANN401, N802 - QGIS's
        """The first corner."""
        self.start = self.toMapCoordinates(event.pos())

    def canvasMoveEvent(self, event: Any) -> None:  # noqa: ANN401, N802 - QGIS's
        """The box so far."""
        if self.start is None:
            return
        end = self.toMapCoordinates(event.pos())
        self.band.setToGeometry(QgsGeometry.fromRect(QgsRectangle(self.start, end)), None)

    def canvasReleaseEvent(self, event: Any) -> None:  # noqa: ANN401, N802 - QGIS's
        """The other corner: the box."""
        start, self.start = self.start, None
        if start is not None:
            self.box(start, self.toMapCoordinates(event.pos()))

    def keyPressEvent(self, event: Any) -> None:  # noqa: ANN401, N802 - QGIS's
        """Esc drops the box being dragged."""
        if event.key() == Qt.Key.Key_Escape:
            self.start = None
            self.band.reset(Qgis.GeometryType.Polygon)
        else:
            super().keyPressEvent(event)

    def deactivate(self) -> None:
        """The tool left: a box being dragged is dropped."""
        self.start = None
        self.band.reset(Qgis.GeometryType.Polygon)
        super().deactivate()
