# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The hand-written parts of the editors the dock shows under the generic panel (C4.5, C4.6), by the step's declared
editor kind (``review_lines``, ``readings``): the plugin names no block, and every word of the block's is the server's
(``<block>.list.suggestion``, ``<block>.btn.accept`` ...); the plugin's own are its tools' and the sync line's.

**Review lines.** Three lists (Suggested by score, Accepted, Rejected) with their counts; a selected row is selected
on the layer and shown in a small preview canvas (the site's thumbnails); its buttons (Accept, Wrong, Remove, Accept
back, Delete for a line drawn by hand) send one change-set each and move to the next row of the list; keys A or
Enter (accept), Del (Wrong), Shift+Del (Remove), N (the next suggestion) while the dock has the focus. Tools: Add line
and the Vertex tool (QGIS's own, on this layer), Split and Join (``editing.tools``), Clear and start over (asked
first). A native Delete of a line is Wrong (F14): the layer's declaration says so.

**Readings.** The azimuth and dip a new reading takes (QGIS's Add Feature tool on the layer: no form), how many are
reviewed, Reviewed and the next, the next not reviewed, Review all; moving, turning (Rotate Point Symbols) and
deleting are QGIS's own tools.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from qgis.core import QgsRectangle
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QKeySequence
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..compat import QShortcut, exec_dialog
from ..core import readings as rd
from ..core import review as rv
from ..core.words import Words
from ..editing.editor import LayerEditor
from ..editing.tools import LineTool
from ..layers.crs import pixel_crs

__all__ = ["DRAWN", "EDITORS", "EditorBase", "ReadingsWidget", "ReviewLinesWidget", "editor_widget"]

_SID = Qt.ItemDataRole.UserRole


def _word(words: Words, block: str, key: str, **values: Any) -> str:  # noqa: ANN401 - a word's values
    """The block's word for ``key`` (the server's dictionary; a missing one reads ``[key]`` and is logged once)."""
    return words.t(f"{block}.{key}", **values)


class EditorBase(QWidget):
    """What both editors share: the sync line, the last word said, the iface's canvas and tools."""

    def __init__(self, editor: LayerEditor, words: Words, iface: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(parent)
        self.editor, self.words, self.iface = editor, words, iface
        self.block = editor.block
        self.layout_ = QVBoxLayout(self)
        self.sync_line = QLabel()
        self.said = QLabel()
        self.said.setWordWrap(True)
        self.said.setVisible(False)
        self.layout_.addWidget(self.sync_line)
        self.layout_.addWidget(self.said)
        editor.changed.connect(self.refresh)
        editor.said.connect(self.say)
        self.tool: Any = None
        #: The sheet's layer (the preview draws the lines over it), set by the dock.
        self.sheet: Any = None

    def say(self, text: str) -> None:
        """Show a line (why a gesture was put back, a refusal)."""
        self.said.setText(text)
        self.said.setVisible(bool(text))

    def refresh(self) -> None:
        """Redraw from the working copy."""
        self.sync_line.setText(self.editor.line())

    def _canvas(self) -> Any:  # noqa: ANN401 - a QgsMapCanvas or None
        return None if self.iface is None else self.iface.mapCanvas()

    def _qgis_tool(self, name: str) -> None:
        """Activate QGIS's own tool ``name`` (``actionAddFeature``, ``actionVertexTool`` ...) on the editor's layer."""
        if self.iface is None or self.editor.layer is None:
            return
        self.iface.setActiveLayer(self.editor.layer)
        action = getattr(self.iface, name, lambda: None)()
        if action is not None:
            action.trigger()

    def _key(self, sequence: str, slot: Any) -> None:  # noqa: ANN401 - a callable
        shortcut = QShortcut(QKeySequence(sequence), self)
        shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(slot)


class ReviewLinesWidget(EditorBase):
    """The review lines' lists, decisions and tools (the module docstring)."""

    def __init__(self, editor: LayerEditor, words: Words, iface: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(editor, words, iface, parent)
        self.tabs = QTabWidget()
        self.lists: dict[str, QListWidget] = {}
        for name in rv.LISTS:
            widget = QListWidget()
            widget.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
            widget.itemSelectionChanged.connect(lambda n=name: self._selected(n))
            self.lists[name] = widget
            self.tabs.addTab(widget, _word(words, self.block, f"list.{name}"))
        self.layout_.addWidget(self.tabs)
        self.preview = QgsMapCanvas()
        self.preview.setMinimumHeight(140)
        self.preview.setDestinationCrs(pixel_crs())
        self.layout_.addWidget(self.preview)
        row = QHBoxLayout()
        self.buttons: dict[str, QPushButton] = {}
        for action, key in (("accept", "btn.accept"), ("accept_back", "btn.accept_back"), ("wrong", "btn.reject"),
                            ("remove", "btn.remove"), ("delete", "btn.delete")):  # fmt: skip
            button = QPushButton(_word(words, self.block, key))
            button.setToolTip(_word(words, self.block, f"{key}_title"))
            button.clicked.connect(lambda _c=False, a=action: self.act(a))
            self.buttons[action] = button
            row.addWidget(button)
        row.addStretch(1)
        self.layout_.addLayout(row)
        tools = QHBoxLayout()
        self.tool_buttons: dict[str, QPushButton] = {}
        for name in ("add", "vertex", "split", "join", "clear"):
            button = QPushButton(
                words.t(f"plugin.ed.tool.{name}") if name != "clear" else _word(words, self.block, "btn.clear")
            )
            button.clicked.connect(lambda _c=False, n=name: self.tool_named(n))
            self.tool_buttons[name] = button
            tools.addWidget(button)
        tools.addStretch(1)
        self.layout_.addLayout(tools)
        self._key("A", lambda: self.act("accept"))
        self._key("Return", lambda: self.act("accept"))
        self._key("Del", lambda: self.act("wrong"))
        self._key("Shift+Del", lambda: self.act("remove"))
        self._key("N", self.next_suggestion)
        self.current: Any = rv.Lists((), (), ())
        self.refresh()

    # ---- the lists --------------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        """The lists as the working copy holds them, the selection kept by id."""
        super().refresh()
        self.current = rv.lists(self.editor.features())
        for i, name in enumerate(rv.LISTS):
            widget = self.lists[name]
            chosen = {it.data(_SID) for it in widget.selectedItems()}
            widget.blockSignals(True)
            widget.clear()
            for row in self.current.of(name):
                widget.addItem(self._item(row))
                if row.id in chosen:
                    widget.item(widget.count() - 1).setSelected(True)
            widget.blockSignals(False)
            title = _word(self.words, self.block, f"list.{name}")
            self.tabs.setTabText(i, f"{title} ({len(self.current.of(name))})")
        self._buttons()

    def _item(self, row: rv.LineRow) -> QListWidgetItem:
        parts = [f"#{row.id}"]
        if row.score is not None:
            parts.append(_word(self.words, self.block, "sel.score", s=f"{row.score:.2f}"))
        if row.length_px is not None:
            parts.append(_word(self.words, self.block, "list.px", n=round(row.length_px)))
        tag = {"drawn": "tag.drawn", "reshaped": "tag.edited"}.get(row.role)
        if row.list == rv.REJECTED:
            tag = "tag.removed" if row.removed else "tag.wrong"
        if tag:
            parts.append(_word(self.words, self.block, tag))
        item = QListWidgetItem(" · ".join(parts))
        item.setData(_SID, row.id)
        return item

    def list_name(self) -> str:
        """The list on show."""
        return rv.LISTS[max(0, self.tabs.currentIndex())]

    def chosen(self) -> list[int]:
        """The selected rows of the list on show."""
        return [int(it.data(_SID)) for it in self.lists[self.list_name()].selectedItems()]

    def choose(self, sid: int | None, list_name: str | None = None) -> None:
        """Select the row ``sid`` (its list shown), on the layer and in the preview."""
        name = list_name or (self.current.find(sid).list if sid is not None and self.current.find(sid) else None)
        if name is None:
            return
        self.tabs.setCurrentIndex(rv.LISTS.index(name))
        widget = self.lists[name]
        widget.clearSelection()
        for i in range(widget.count()):
            item = widget.item(i)
            if item is not None and item.data(_SID) == sid:
                item.setSelected(True)
                widget.setCurrentItem(item)
                return

    def _selected(self, name: str) -> None:
        if name != self.list_name():
            return
        ids = self.chosen()
        self.editor.select(ids)
        self._preview(ids)
        self._buttons()

    def _preview(self, ids: Sequence[int]) -> None:
        layer = self.editor.layer
        if layer is None or not ids:
            return
        bounds = [f.geometry().boundingBox() for f in layer.getSelectedFeatures()]
        if not bounds:
            return
        x0, y0 = min(b.xMinimum() for b in bounds), min(b.yMinimum() for b in bounds)
        x1, y1 = max(b.xMaximum() for b in bounds), max(b.yMaximum() for b in bounds)
        margin = max(x1 - x0, y1 - y0, 20.0)
        box = QgsRectangle(x0 - margin, y0 - margin, x1 + margin, y1 + margin)
        layers = [layer] + ([self.sheet] if self.sheet is not None else [])
        self.preview.setLayers(layers)
        self.preview.setExtent(box)
        self.preview.refresh()
        canvas = self._canvas()
        if canvas is not None:
            canvas.setExtent(box)
            canvas.refresh()

    def _buttons(self) -> None:
        rows = [r for r in (self.current.find(sid) for sid in self.chosen()) if r is not None]
        offered = set(rv.actions_for(rows[0])) if rows else set()
        for action, button in self.buttons.items():
            button.setVisible(action in offered or (not rows and action in ("accept", "wrong", "remove")))
            button.setEnabled(action in offered)

    # ---- decisions and tools ----------------------------------------------------------------------------------------

    def act(self, action: str) -> None:
        """A decision on the selected rows of the list on show (the module docstring), then the next row."""
        name, ids = self.list_name(), self.chosen()
        rows = [r for r in (self.current.find(s) for s in ids) if r is not None]
        if not rows or any(action not in rv.actions_for(r) for r in rows):
            return
        if self.editor.decide(rv.decision(action, ids, draft=self.editor.draft_entry)):
            self.choose(rv.next_row(self.current, name, ids), name)

    def next_suggestion(self) -> None:
        """The next suggestion (after the selected one, else the best)."""
        rows = self.current.of(rv.SUGGESTED)
        if not rows:
            return
        chosen = self.chosen() if self.list_name() == rv.SUGGESTED else []
        at = [i for i, r in enumerate(rows) if r.id in chosen]
        nxt = rows[(at[-1] + 1) % len(rows)] if at else rows[0]
        self.choose(nxt.id, rv.SUGGESTED)

    def tool_named(self, name: str) -> None:
        """A tool button: QGIS's Add Feature or Vertex tool on the layer, Split, Join, or Clear (asked first)."""
        if name == "add":
            self._qgis_tool("actionAddFeature")
        elif name == "vertex":
            self._qgis_tool("actionVertexTool")
        elif name in ("split", "join"):
            self.line_tool(name)
        elif name == "clear":
            self.clear()

    def line_tool(self, name: str) -> LineTool | None:
        """Split or Join on the main canvas (``editing.tools``)."""
        canvas, layer = self._canvas(), self.editor.layer
        if canvas is None or layer is None:
            return None

        def split(ids: list[int], x: float, y: float) -> None:
            self.editor.decide([{"op": {"type": "split", "id": ids[0], "x": x, "y": y}}])

        def join(ids: list[int], _x: float, _y: float) -> None:
            self.editor.decide([{"op": {"type": "join", "a": ids[0], "b": ids[1]}}])

        self.tool = LineTool(canvas, layer, 1 if name == "split" else 2, split if name == "split" else join)
        self.tool.missed.connect(lambda: self.say(self.words.t("plugin.ed.missed")))
        canvas.setMapTool(self.tool)
        return self.tool

    def clear(self, *, ask: bool = True) -> None:
        """Clear and start over: every row deleted, the iteration back to 0 (one Undo brings them back)."""
        if ask:
            n = {k: len(self.current.of(v)) for k, v in (("s", rv.SUGGESTED), ("a", rv.ACCEPTED), ("r", rv.REJECTED))}
            box = QMessageBox(self)
            box.setWindowTitle(_word(self.words, self.block, "clear_dlg.title"))
            box.setText(_word(self.words, self.block, "clear_dlg.body", **n))
            go = box.addButton(_word(self.words, self.block, "clear_dlg.ok"), QMessageBox.ButtonRole.DestructiveRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            exec_dialog(box)
            if box.clickedButton() != go:
                return
        self.editor.decide(rv.decision("clear", []))

    def open_suggestions(self) -> int:
        """How many suggestions are still open (the Confirm question asks about them)."""
        return len(self.current.of(rv.SUGGESTED))


class ReadingsWidget(EditorBase):
    """The readings' values and review walk (the module docstring)."""

    def __init__(self, editor: LayerEditor, words: Words, iface: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(editor, words, iface, parent)
        values = QHBoxLayout()
        self.azimuth = QDoubleSpinBox()
        self.azimuth.setRange(0.0, 359.99)
        self.azimuth.setDecimals(1)
        self.dip = QDoubleSpinBox()
        self.dip.setRange(0.0, 90.0)
        self.dip.setDecimals(1)
        self.dip.setValue(30.0)
        values.addWidget(QLabel(_word(words, self.block, "set.azimuth")))
        values.addWidget(self.azimuth)
        values.addWidget(QLabel(_word(words, self.block, "set.dip")))
        values.addWidget(self.dip)
        self.layout_.addLayout(values)
        editor.defaults = lambda: rd.new_values(self.azimuth.value(), self.dip.value())
        self.progress = QLabel()
        self.layout_.addWidget(self.progress)
        row = QHBoxLayout()
        self.buttons: dict[str, QPushButton] = {}
        for name, key, slot in (
            ("add", "plugin.ed.tool.add_point", lambda: self._qgis_tool("actionAddFeature")),
            ("review", "btn.review", self.review_next),
            ("next", "btn.next", self.next_unreviewed),
            ("review_all", "btn.review_all", self.review_all),
            ("delete", "btn.delete", self.delete),
        ):
            text = words.t(key) if key.startswith("plugin.") else _word(words, self.block, key, n=0)
            button = QPushButton(text)
            button.clicked.connect(lambda _c=False, s=slot: s())
            self.buttons[name] = button
            row.addWidget(button)
        row.addStretch(1)
        self.layout_.addLayout(row)
        self._key("Return", self.review_next)
        self._key("N", self.next_unreviewed)
        self._key("Del", self.delete)
        self.walk: list[rd.Reading] = []
        self.refresh()

    def refresh(self) -> None:
        """How far the review is."""
        super().refresh()
        self.walk = rd.readings(self.editor.features())
        done = rd.progress(self.walk)
        key = "review.done" if done.total and done.reviewed == done.total else "review.progress"
        self.progress.setText(_word(self.words, self.block, key, r=done.reviewed, n=done.total))
        self.buttons["review_all"].setText(
            _word(self.words, self.block, "btn.review_all", n=done.total - done.reviewed)
        )
        self.buttons["review_all"].setEnabled(done.reviewed < done.total)

    def next_unreviewed(self) -> int | None:
        """Select the next reading not reviewed (after the selected one)."""
        chosen = self.editor.selected()
        sid = rd.next_unreviewed(self.walk, after=max(chosen) if chosen else None)
        if sid is not None:
            self.editor.select([sid])
            layer, canvas = self.editor.layer, self._canvas()
            if canvas is not None and layer is not None:
                canvas.zoomToSelected(layer)
        return sid

    def review_next(self) -> None:
        """Mark the selected readings Reviewed, then the next one not reviewed."""
        chosen = self.editor.selected()
        if chosen and self.editor.decide(rd.review(chosen, draft=self.editor.draft_entry)):
            self.walk = [r._replace(reviewed=r.reviewed or r.id in chosen) for r in self.walk]
        self.next_unreviewed()

    def review_all(self) -> None:
        """Every reading Reviewed, one Undo takes it back."""
        self.editor.decide(rd.review_all())

    def delete(self) -> None:
        """Delete the selected readings: a gesture as QGIS's own Delete makes."""
        layer = self.editor.layer
        if layer is None or not layer.selectedFeatureCount() or not layer.isEditable():
            return
        layer.beginEditCommand("delete")
        layer.deleteSelectedFeatures()
        layer.endEditCommand()


#: The editor kinds this plugin draws (a step that declares another is edited on the website): P5.2's two here, P5.3's
#: viewers (``ui.viewers``) and areas (``ui.areas``), P5.4's legend (``ui.legend``), P5.5's control points
#: (``ui.points``).
EDITORS: dict[str, Any] = {"review_lines": ReviewLinesWidget, "readings": ReadingsWidget}


def editor_widget(kind: str, editor: Any, words: Words, iface: Any, session: Any = None) -> QWidget:  # noqa: ANN401
    """The widget of the editor kind ``kind`` (``session``: the map session, whose read layers some editors use)."""
    from .areas import ClassesWidget, MaskAreaWidget, PartitionWidget  # noqa: PLC0415 - they import this module
    from .legend import legend_widget  # noqa: PLC0415
    from .viewers import RastersWidget  # noqa: PLC0415

    if kind in ("viewer", "level_rasters"):
        return RastersWidget(editor, words, iface)
    if kind.startswith("legend_"):
        return legend_widget(kind, editor, words, iface, session)
    if kind == "control_points":
        from .points import ControlPointsWidget  # noqa: PLC0415 - it imports this module

        return ControlPointsWidget(editor, words, iface, session)
    areas = {"mask_area": MaskAreaWidget, "partition": PartitionWidget, "classes": ClassesWidget}
    if kind in areas:
        return areas[kind](editor, words, iface, session)
    widget: QWidget = EDITORS[kind](editor, words, iface)
    return widget


#: Every kind :func:`editor_widget` draws (a test holds it equal to ``core.panel.EDITOR_KINDS``).
DRAWN: frozenset[str] = frozenset(
    {*EDITORS, "viewer", "level_rasters", "mask_area", "partition", "classes", "legend_areas", "legend_pairs",
     "legend_tree", "control_points"}
)  # fmt: skip
