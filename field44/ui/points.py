# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""Georeferencing's control points under the generic panel (C4.7, the ``control_points`` editor kind): the pairs a
registration is fitted to, edited in Sheet view (F2), and the Earth view to look at the result.

**The pairs** are the ``points`` draft's working copy (``editing.editor.LayerEditor``): QGIS's Move Feature moves a
pair's sheet place (``move_image``), Delete deletes the selection (``delete_points``); the form sets the selected pair's
role, use, note and Earth coordinates as one native attribute edit each (``set_point``); + Add pair takes a click on the
sheet and the Earth place typed (``add_point``, an op entry: a new pair needs both); Reset to Stage 1 (asked first). The
table lists every pair with its role, use and residual (the block's own ``points`` layer, read again after each move).
Stage 2 opening on Stage 1's points not seeded yet seeds them, as the site does (``reset_points``, once).

**Stage 1 at work**: its public activity lines and the pairs placed so far; **the result**: each panel's statistics,
and whether the points changed since the last Run. **Geographic map** / **Original sheet** switch between the Earth
view (``session.earth.EarthView``) and Sheet view; on the Earth, the confirmed layers of every block once the
georeferencing is confirmed. Every word is the server's (``georeferencing.*``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from qgis.gui import QgsMapToolEmitPoint
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ..compat import exec_dialog
from ..core import points as pt
from ..core.words import Words
from .editors import EditorBase

__all__ = ["ControlPointsWidget"]

_ID = Qt.ItemDataRole.UserRole


class ControlPointsWidget(EditorBase):
    """The control points (the module docstring)."""

    def __init__(self, editor: Any, words: Words, iface: Any, session: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        self.session = session
        super().__init__(editor, words, iface, parent)
        t = words.t
        self.activity = QLabel()
        self.activity.setWordWrap(True)
        self.stale = QLabel(t("georeferencing.points.stale"))
        self.stale.setWordWrap(True)
        self.summary = QLabel()
        self.stats = QLabel()
        self.stats.setWordWrap(True)
        for w in (self.activity, self.stale, self.summary, self.stats):
            self.layout_.addWidget(w)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([t("georeferencing.points.col_id"), t("georeferencing.points.col_role"),
                                              t("georeferencing.points.col_use"), t("georeferencing.points.col_err")])  # fmt: skip
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._chosen)
        self.layout_.addWidget(self.table)
        form = QFormLayout()
        self.role = QComboBox()
        self.role.addItem(t("georeferencing.role.fit"), "fit")
        self.role.addItem(t("georeferencing.role.check"), "check")
        self.role.activated.connect(lambda _i: self.set_fields({"role": self.role.currentData()}))
        self.enabled = QCheckBox(t("georeferencing.points.col_use"))
        self.enabled.clicked.connect(lambda on: self.set_fields({"enabled": bool(on)}))
        self.lon, self.lat = QLineEdit(), QLineEdit()
        self.lon.editingFinished.connect(lambda: self._typed("lon", self.lon))
        self.lat.editingFinished.connect(lambda: self._typed("lat", self.lat))
        self.note = QLineEdit()
        self.note.editingFinished.connect(lambda: self._typed("note", self.note))
        self.inspector = QLabel()
        form.addRow(self.inspector)
        form.addRow(t("georeferencing.points.col_role"), self.role)
        form.addRow(self.enabled)
        self.lon_label, self.lat_label = QLabel(), QLabel()
        form.addRow(self.lon_label, self.lon)
        form.addRow(self.lat_label, self.lat)
        form.addRow(t("georeferencing.observation"), self.note)
        self.layout_.addLayout(form)
        self.buttons = {
            "move": self._button(
                t("georeferencing.tool.points"),
                lambda: self._qgis_tool("actionMoveFeature"),
                t("georeferencing.tool.points.help"),
            ),  # fmt: skip
            "add": self._button(t("georeferencing.points.add"), self.add_tool),
            "delete": self._button(t("georeferencing.points.delete"), self.delete),
            "reset": self._button(t("georeferencing.points.reset"), self.reset),
        }
        self.views = {
            "geo": self._button(t("georeferencing.view.geo"), self.earth),
            "sheet": self._button(t("georeferencing.view.sheet"), self.sheet_view),
            "confirmed": self._button(t("plugin.earth.confirmed"), self.confirmed),
        }
        self._row(*self.buttons.values())
        self._row(*self.views.values())
        self.points: list[pt.Point] = []
        self.panels: list[pt.Panel] = []
        self.crs: dict[str, str] = {}
        self._seeded_at: str | None = None
        self._reading = False
        self._read_rev: int | None = None
        editor.replied.connect(self.read)
        if session is not None:
            session.block_changed.connect(self._block_moved)
            session.earth.changed.connect(self.refresh)
        self.read()
        self.on_block(self.view())

    # ---- helpers ------------------------------------------------------------------------------------------------------

    def view(self) -> Mapping[str, Any]:
        """The block's view as last read."""
        return {} if self.session is None else self.session.blocks.get(self.block) or {}

    def _row(self, *buttons: QPushButton) -> None:
        row = QHBoxLayout()
        for b in buttons:
            row.addWidget(b)
        row.addStretch(1)
        self.layout_.addLayout(row)

    def _button(self, text: str, slot: Any, tip: str = "") -> QPushButton:  # noqa: ANN401 - a callable
        b = QPushButton(text)
        if tip:
            b.setToolTip(tip)
        b.clicked.connect(lambda _c=False: slot())
        return b

    # ---- reading ------------------------------------------------------------------------------------------------------

    def _block_moved(self, block: str, view: Any) -> None:  # noqa: ANN401 - a BlockView
        if block == self.block:
            try:
                self.on_block(view)
            except RuntimeError as err:  # a widget QGIS deleted meanwhile (no exception leaves a slot)
                self.editor.log.warning(f"{self.block}: {err}")

    def on_block(self, view: Mapping[str, Any]) -> None:
        """Stage 1's activity, the stale line, the statistics; the seeding once (the module docstring)."""
        extras = view.get("extras") or {}
        live = any(((s or {}).get("job") or {}).get("state") in ("queued", "running") for s in view.get("steps") or ())
        lines = pt.activity(view) if live else []
        if live and extras.get("live_points_count"):
            lines.append(self.words.t("georeferencing.agent.so_far_pairs", n=int(extras["live_points_count"])))
        self.activity.setText("\n".join(lines))
        self.activity.setVisible(bool(lines))
        self.stale.setVisible(bool(extras.get("points_stale")))
        self.panels = pt.panels(view)
        stats = []
        for panel in self.panels:
            rows = [f"{self.words.t(w)}: {v}" for w, v in pt.statistics(panel)]
            stats.append(f"{panel.title}: " + " · ".join(rows))
        self.stats.setText("\n".join(stats))
        self.stats.setVisible(bool(stats))
        key = str(extras.get("stage1_key") or "")
        if self.editor.sync is not None and pt.needs_seeding(view) and self._seeded_at != key and self.editor.editable:
            self._seeded_at = key  # once per Stage 1 result
            self.editor.decide(pt.reset())
        rev = int(((view.get("drafts") or {}).get(self.editor.draft) or {}).get("rev") or 0)
        if rev != self._read_rev:
            self.read()
        self.refresh()

    def read(self) -> None:
        """Read the pairs again (the block's own ``points`` layer), one read at a time."""
        if self.session is None or self._reading:
            return
        self._reading = True
        rev = int(((self.view().get("drafts") or {}).get(self.editor.draft) or {}).get("rev") or 0)

        def done(payload: Any) -> None:  # noqa: ANN401 - the points layer
            self._reading = False
            self._read_rev = int(payload.get("rev") or rev)
            self.points = pt.points(payload)
            self.crs = {str(p.get("panel_id")): str(p.get("coordinate_crs") or "")
                        for p in payload.get("panels") or () if isinstance(p, Mapping)}  # fmt: skip
            self._fill()
            earth = self.session.earth
            if earth.active:
                earth.show_points(self.points)
            sync = self.editor.sync
            if sync is not None and sync.rev > self._read_rev:
                self.read()

        def failed(error: BaseException) -> None:
            self._reading = False
            self.editor._say_error(error)

        self.session.site_layer(self.block, "points", done, failed)

    # ---- drawing ------------------------------------------------------------------------------------------------------

    def _fill(self) -> None:
        chosen = set(self.chosen())
        t = self.words.t
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.points))
        for i, p in enumerate(self.points):
            cells = [p.obs_id, t(f"georeferencing.role.{p.role}"), "✓" if p.enabled else "—",
                     "" if p.residual_m is None else t("georeferencing.m", n=f"{p.residual_m:.1f}")]  # fmt: skip
            for j, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setData(_ID, p.id)
                self.table.setItem(i, j, item)
            if p.id in chosen:
                self.table.selectRow(i)
        self.table.blockSignals(False)
        fit = sum(1 for p in self.points if p.role == "fit" and p.enabled)
        check = sum(1 for p in self.points if p.role == "check" and p.enabled)
        self.summary.setText(t("georeferencing.points.summary", fit=fit, check=check) if self.points
                             else t("georeferencing.points.needs_stage1"))  # fmt: skip
        self._inspect()

    def refresh(self) -> None:
        """The sync line, the buttons on while the editor takes a gesture, the view's buttons."""
        super().refresh()
        if not hasattr(self, "views"):
            return
        for button in self.buttons.values():
            button.setEnabled(self.editor.editable)
        earth = None if self.session is None else self.session.earth
        on = earth is not None and earth.active
        self.views["geo"].setEnabled(bool(self.panels) and not on)
        self.views["sheet"].setEnabled(on)
        confirmed = (
            self.session is not None
            and str(((self.session.frame or {}).get("earth") or {}).get("state")) == "confirmed"
        )
        self.views["confirmed"].setEnabled(on and confirmed)

    # ---- the selected pair --------------------------------------------------------------------------------------------

    def chosen(self) -> list[int]:
        """The selected pairs' rows."""
        if not hasattr(self, "table"):
            return []
        rows = {i.row() for i in self.table.selectedIndexes()}
        out = []
        for r in sorted(rows):
            item = self.table.item(r, 0)
            if item is not None:
                out.append(int(item.data(_ID)))
        return out

    def choose(self, point_id: int) -> None:
        """Select the pair ``point_id`` (in the table and on the layer)."""
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item is not None and item.data(_ID) == point_id:
                self.table.selectRow(r)
                return

    def point(self) -> pt.Point | None:
        """The one pair selected, or None."""
        ids = self.chosen()
        return next((p for p in self.points if p.id == ids[0]), None) if len(ids) == 1 else None

    def _chosen(self) -> None:
        self.editor.select(self.chosen())
        self._inspect()

    def _inspect(self) -> None:
        p = self.point()
        t = self.words.t
        for w in (self.role, self.enabled, self.lon, self.lat, self.note):
            w.setEnabled(p is not None and self.editor.editable)
        crs = "" if p is None else self.crs.get(p.panel_id, "")
        self.lon_label.setText(t("georeferencing.points.field_lon", crs=crs))
        self.lat_label.setText(t("georeferencing.points.field_lat", crs=crs))
        if p is None:
            self.inspector.setText("")
            return
        self.inspector.setText(t("georeferencing.points.inspector", id=p.obs_id))
        self.role.setCurrentIndex(max(0, self.role.findData(p.role)))
        self.enabled.setChecked(p.enabled)
        self.lon.setText(f"{p.lon:.7f}")
        self.lat.setText(f"{p.lat:.7f}")
        self.note.setText(p.note)

    def _typed(self, name: str, line: QLineEdit) -> None:
        p = self.point()
        if p is None:
            return
        if name == "note":
            if line.text() != p.note:
                self.set_fields({"note": line.text()})
            return
        try:
            value = float(line.text())
        except ValueError:
            self._inspect()
            return
        if abs(value - getattr(p, name)) > 1e-9:
            self.set_fields({name: value})

    def set_fields(self, values: Mapping[str, Any]) -> bool:
        """The selected pair's fields as ONE native attribute edit (the layer's declared edits make ``set_point``)."""
        p, layer = self.point(), self.editor.layer
        fid = None if p is None else self.editor.fid(p.id)
        if layer is None or fid is None or not layer.isEditable():
            return False
        fields = layer.fields()
        layer.beginEditCommand("point")
        for name, value in values.items():
            at = fields.indexOf(name)
            if at >= 0:
                layer.changeAttributeValue(fid, at, value)
        layer.endEditCommand()
        return True

    # ---- the tools ----------------------------------------------------------------------------------------------------

    def add_tool(self) -> QgsMapToolEmitPoint | None:
        """+ Add pair: a click on the sheet, then the Earth place typed."""
        canvas = self._canvas()
        if canvas is None:
            return None
        self.say(self.words.t("georeferencing.points.add_sheet_hint"))
        self.tool = QgsMapToolEmitPoint(canvas)
        self.tool.canvasClicked.connect(lambda point, _button: self._add_dialog(point.x(), point.y()))
        canvas.setMapTool(self.tool)
        return self.tool

    def _add_dialog(self, x: float, y: float) -> None:
        t = self.words.t
        dialog = QDialog(self)
        dialog.setWindowTitle(t("georeferencing.points.add"))
        form = QFormLayout(dialog)
        panel = QComboBox()
        for p in self.panels:
            panel.addItem(p.title, p.panel_id)
        lon, lat = QDoubleSpinBox(), QDoubleSpinBox()
        lon.setRange(-360.0, 360.0)
        lat.setRange(-90.0, 90.0)
        for box in (lon, lat):
            box.setDecimals(7)
        form.addRow(t("georeferencing.panel"), panel)
        form.addRow(t("georeferencing.points.field_lon", crs=""), lon)
        form.addRow(t("georeferencing.points.field_lat", crs=""), lat)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if exec_dialog(dialog):
            self.add_pair(x, y, lon.value(), lat.value(), panel_id=panel.currentData())

    def add_pair(self, x: float, y: float, lon: float, lat: float, *, panel_id: str | None = None) -> bool:
        """A new pair: the sheet's place (the plane) and the Earth's (degrees in the panel's system)."""
        panel = panel_id or (self.panels[0].panel_id if self.panels else None)
        if panel is None:
            self.say(self.words.t("georeferencing.points.needs_stage1"))
            return False
        return bool(self.editor.decide(pt.add_pair(panel, x, y, lon, lat)))

    def delete(self) -> bool:
        """Delete the selected pairs: one gesture, as QGIS's own Delete makes."""
        layer = self.editor.layer
        if layer is None or not layer.selectedFeatureCount() or not layer.isEditable():
            return False
        layer.beginEditCommand("delete")
        layer.deleteSelectedFeatures()
        layer.endEditCommand()
        return True

    def reset(self, *, ask: bool = True) -> bool:
        """Every pair back to Stage 1's (asked first)."""
        if ask:
            answer = QMessageBox.question(self, self.words.t("georeferencing.points.reset"),
                                          self.words.t("georeferencing.points.reset") + "?")  # fmt: skip
            if answer != QMessageBox.StandardButton.Yes:
                return False
        return bool(self.editor.decide(pt.reset()))

    # ---- the Earth ----------------------------------------------------------------------------------------------------

    def earth(self) -> None:
        """The Earth view: the registered panels over the basemap, the pairs' two places."""
        if self.session is not None:
            self.session.earth.enter(self.view(), self.points)
            self.refresh()

    def sheet_view(self) -> None:
        """Back to Sheet view (where the pairs are edited)."""
        if self.session is not None:
            self.session.earth.leave()
            self.refresh()

    def confirmed(self) -> None:
        """The confirmed layers of every block on the Earth (the download's ``.gpkg``)."""
        if self.session is not None:
            self.session.earth.add_confirmed()
