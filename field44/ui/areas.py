# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The editors of areas (C4.2, C4.4): the hand-written parts under the generic panel for the editor kinds
``mask_area`` (a raster mask edited by areas), ``partition`` (polygons whose borders are edited) and ``classes`` (a
class per polygon). The plugin names no block: each finds its layers by what the catalogue declares (the polygon layer
of its draft, the table without geometry of its draft) and every word of the block's is the server's.

**Areas of a mask** (``mask_area``): Add area and Remove area draw a ring corner by corner (``editing.tools
.CaptureTool``) and send it as ONE op (``area {mode, points}``: a raster draft takes one op a change-set); Fill in and
Clear ask first, then send ``fill {mode}``. After each reply the session reads the outline again whole.

**Borders** (``partition``): the borders' layer is QGIS's to edit with its Vertex tool (topological editing on while
the block is open, so a junction moves on every border there): each gesture is one change-set, the vertex difference
the server's to explain (``move``, ``insert``, ``delete``), refused whole and put back when it cannot. A border is never
drawn by hand (use Slice); deleting one merges its two sides. Slice draws a line across the selected polygon (else the
polygon the line runs through most): ``slice {polygon, line}``; Cut draws a ring inside one polygon: ``cut {polygon}``;
Merge takes the selected polygons, offered only when the server's dry run says they merge (the plugin has no copy of
the rule). Hard Trace is the website's (O10): a line and a button that opens the block there.

**Classes** (``classes``): the palette (the legend's entries with their symbols, index and words, a filter field; no
matching symbol; water when the draft tells it): a click assigns the selected polygons; the inspector (the selected
polygon's class and the model's candidates); Reset, Reviewed and the next, the next not reviewed, Review all. QGIS's
own selection tools pick the polygons; the polygons are drawn in their entry's colour, reviewed ones outlined.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from typing import Any

from qgis.core import (
    Qgis,
    QgsFeatureRequest,
    QgsFillSymbol,
    QgsGeometry,
    QgsPointXY,
    QgsProperty,
    QgsSingleSymbolRenderer,
)
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QIcon, QPixmap
from qgis.PyQt.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QWidget,
)

from ..compat import is_null, symbol_property
from ..core import classes as cl
from ..core.words import Words
from ..editing.tools import CaptureTool
from .editors import EditorBase

__all__ = ["ClassesWidget", "MaskAreaWidget", "PartitionWidget"]

_ID = Qt.ItemDataRole.UserRole


def _catalogue(session: Any, block: str) -> Mapping[str, Any]:  # noqa: ANN401 - a MapSession
    state = None if session is None else session.server.state
    return {} if state is None else state.blocks.get(block) or {}


def _ids(layer: Any) -> list[int]:  # noqa: ANN401 - a QgsVectorLayer
    """The server ids of ``layer``'s selected features."""
    if layer is None:
        return []
    out = []
    for f in layer.selectedFeatures():
        sid = f["fid_server"]
        if not is_null(sid):
            out.append(int(sid))
    return sorted(out)


class _AreasBase(EditorBase):
    """What the three share: the session (the block's read layers), its button row, the capture tool."""

    #: Open the block on the website (the dock opens the person's browser).
    website = pyqtSignal(str)

    def __init__(self, editor: Any, words: Words, iface: Any, session: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        self.session = session
        super().__init__(editor, words, iface, parent)
        if session is not None:
            session.layers_changed.connect(self._layers_moved)

    def _layers_moved(self, block: str) -> None:
        if block == self.block:
            self.refresh()

    def _short(self) -> None:
        self.say(self.words.t("plugin.ed.short"))

    def _row(self, *buttons: QPushButton) -> QHBoxLayout:
        row = QHBoxLayout()
        for b in buttons:
            row.addWidget(b)
        row.addStretch(1)
        self.layout_.addLayout(row)
        return row

    def _button(self, text: str, slot: Any, tip: str = "") -> QPushButton:  # noqa: ANN401 - a callable
        b = QPushButton(text)
        if tip:
            b.setToolTip(tip)
        b.clicked.connect(lambda _c=False: slot())
        return b

    def _capture(self, *, ring: bool, done: Any) -> CaptureTool | None:  # noqa: ANN401 - a callable
        """A capture tool on the main canvas (the module docstring); None without one (a test draws by calls)."""
        canvas = self._canvas()
        if canvas is None:
            return None
        self.tool = CaptureTool(canvas, ring=ring, done=done)
        self.tool.short.connect(self._short)
        canvas.setMapTool(self.tool)
        return self.tool


class MaskAreaWidget(_AreasBase):
    """A raster mask's areas (the module docstring)."""

    def __init__(self, editor: Any, words: Words, iface: Any, session: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(editor, words, iface, session, parent)
        b, t = self.block, words.t
        self.buttons = {
            "add": self._button(t(f"{b}.tool.add"), lambda: self.draw("add")),
            "erase": self._button(t(f"{b}.tool.erase"), lambda: self.draw("erase")),
            "fill_add": self._button(t(f"{b}.fill.add"), lambda: self.fill("add"), t(f"{b}.fill.add_title")),
            "fill_erase": self._button(t(f"{b}.fill.erase"), lambda: self.fill("erase"), t(f"{b}.fill.erase_title")),
        }
        self._row(*self.buttons.values())
        self.refresh()

    def refresh(self) -> None:
        """The sync line, the buttons on while the editor takes a gesture."""
        super().refresh()
        for button in self.buttons.values():
            button.setEnabled(self.editor.editable)

    def draw(self, mode: str) -> CaptureTool | None:
        """Add area (``add``) or Remove area (``erase``): a ring drawn on the main canvas."""
        return self._capture(ring=True, done=lambda points: self.area(mode, points))

    def area(self, mode: str, points: list[list[float]]) -> bool:
        """One area op: the ring ``points`` (the plane) added to or removed from the mask."""
        return self.editor.decide([{"op": {"type": "area", "mode": mode, "points": points}}])

    def fill(self, mode: str, *, ask: bool = True) -> bool:
        """Fill in (``add``) or Clear (``erase``) the whole mask, asked first."""
        if ask:
            answer = QMessageBox.question(
                self, self.words.t("plugin.dock"), self.words.t(f"{self.block}.fill.{mode}_title")
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        return self.editor.decide([{"op": {"type": "fill", "mode": mode}}])


class PartitionWidget(_AreasBase):
    """Borders of polygons (the module docstring)."""

    def __init__(self, editor: Any, words: Words, iface: Any, session: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(editor, words, iface, session, parent)
        editor.refusals = {"plugin.edit.no_add": "plugin.ed.use_slice"}
        b, t = self.block, words.t
        self.selection = QLabel()
        self.layout_.addWidget(self.selection)
        self.buttons = {
            "vertex": self._button(t("plugin.ed.tool.vertex"), lambda: self._qgis_tool("actionVertexTool")),
            "slice": self._button(t(f"{b}.tool.slice"), self.draw_slice, t(f"{b}.tool.slice.help")),
            "cut": self._button(t(f"{b}.tool.cut"), self.draw_cut, t(f"{b}.tool.cut.help")),
            "merge": self._button(t(f"{b}.merge.btn", n=0), self.merge, t(f"{b}.merge.title")),
        }
        self._row(*self.buttons.values())
        self.site = QLabel(f"{t(f'{b}.ht.row')}: {t('plugin.panel.edit_on_site')}")
        self.site.setWordWrap(True)
        go = self._button(t("plugin.map.website"), lambda: self.website.emit(self.block))
        self.layout_.addWidget(self.site)
        self._row(go)
        #: The selection the last dry run answered for, and whether they merge.
        self.checked: tuple[tuple[int, ...], bool | None] = ((), None)
        self._watched: Any = None
        self.refresh()

    def polygons(self) -> Any:  # noqa: ANN401 - a QgsVectorLayer
        """The block's polygon layer of this draft (the catalogue's), as the session last read it."""
        for f in _catalogue(self.session, self.block).get("features") or ():
            if f.get("draft") == self.editor.draft and f.get("geometry") == "Polygon":
                return self.session.layer(self.block, str(f.get("name")))
        return None

    def refresh(self) -> None:
        """The sync line, the selection, the Merge button as the last dry run said."""
        super().refresh()
        layer = self.polygons()
        if layer is not None and layer is not self._watched:
            self._watched = layer
            layer.selectionChanged.connect(self._selection_moved)  # a bound slot: gone with this widget (Q13)
        ids = tuple(_ids(layer))
        t, b = self.words.t, self.block
        self.selection.setText(t(f"{b}.sel", n=len(ids)) if ids else t(f"{b}.sel.none"))
        self.buttons["merge"].setText(t(f"{b}.merge.btn", n=len(ids)))
        ok = self.checked[0] == ids and self.checked[1] is True
        self.buttons["merge"].setEnabled(self.editor.editable and len(ids) >= 2 and ok)
        for name in ("slice", "cut", "vertex"):
            self.buttons[name].setEnabled(self.editor.editable)

    def _selection_moved(self, *_args: Any) -> None:  # noqa: ANN401 - the signal's sets
        try:
            self._selected()
        except RuntimeError as err:  # a widget QGIS deleted meanwhile: nothing to draw (no exception leaves a slot)
            self.editor.log.warning(f"{self.block}: the selection's check: {err}")

    def _selected(self) -> None:
        """The polygons' selection moved: ask the server whether they merge (a dry run)."""
        ids = tuple(_ids(self.polygons()))
        self.checked = (ids, None)
        self.refresh()
        if len(ids) < 2:
            if ids:
                self.say(self.words.t(f"{self.block}.merge.few"))
            return

        def answered(error: BaseException | None) -> None:
            if self.checked[0] != ids:
                return  # the selection moved again since
            self.checked = (ids, error is None)
            if error is not None:
                self.editor._say_error(error)
            self.refresh()

        self.editor.dry(self._merge_entries(ids), answered)

    def _merge_entries(self, ids: tuple[int, ...]) -> list[dict]:
        return [{"op": {"type": "merge", "ids": list(ids)}}]

    def merge(self) -> bool:
        """Merge the selected polygons (offered once the dry run said they merge)."""
        ids = tuple(_ids(self.polygons()))
        if len(ids) < 2:
            self.say(self.words.t(f"{self.block}.merge.few"))
            return False
        return self.editor.decide(self._merge_entries(ids))

    def draw_slice(self) -> CaptureTool | None:
        """Slice: a line drawn across a polygon."""
        return self._capture(ring=False, done=self.slice)

    def draw_cut(self) -> CaptureTool | None:
        """Cut: a ring drawn inside a polygon."""
        return self._capture(ring=True, done=self.cut)

    def polygon_of(self, line: list[list[float]]) -> int | None:
        """The polygon a slice cuts: the one selected, else the one the line runs through most (the local copy of
        the server's polygons), or None."""
        layer = self.polygons()
        chosen = _ids(layer)
        if len(chosen) == 1:
            return chosen[0]
        if layer is None:
            return None
        shape = QgsGeometry.fromPolylineXY([QgsPointXY(x, y) for x, y in line])
        best: tuple[float, int] | None = None
        for f in layer.getFeatures(QgsFeatureRequest().setFilterRect(shape.boundingBox())):
            inside = f.geometry().intersection(shape).length()
            sid = f["fid_server"]
            if inside > 0 and not is_null(sid) and (best is None or inside > best[0]):
                best = (inside, int(sid))
        return None if best is None else best[1]

    def slice(self, line: list[list[float]]) -> bool:
        """Slice the polygon :meth:`polygon_of` names along ``line`` (the plane)."""
        polygon = self.polygon_of(line)
        if polygon is None:
            self.say(self.words.t(f"{self.block}.slice.one"))
            return False
        return self.editor.decide([{"op": {"type": "slice", "polygon": polygon, "line": line}}])

    def cut(self, ring: list[list[float]]) -> bool:
        """Cut the ring ``ring`` (the plane) out of the polygon it lies in."""
        return self.editor.decide([{"op": {"type": "cut", "polygon": ring}}])


class ClassesWidget(_AreasBase):
    """A class per polygon (the module docstring)."""

    def __init__(self, editor: Any, words: Words, iface: Any, session: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(editor, words, iface, session, parent)
        b, t = self.block, words.t
        self.counts = QLabel()
        self.counts.setWordWrap(True)
        self.inspector = QLabel()
        self.inspector.setWordWrap(True)
        self.layout_.addWidget(self.counts)
        self.layout_.addWidget(self.inspector)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(t(f"{b}.classify.search_ph"))
        self.filter.textChanged.connect(lambda _t: self._fill_palette())
        self.layout_.addWidget(self.filter)
        self.palette = QListWidget()
        self.palette.setToolTip(t(f"{b}.classify.palette"))
        self.palette.itemClicked.connect(lambda item: self.assign(item.data(_ID)))
        self.layout_.addWidget(self.palette)
        self.buttons = {
            "none": self._button(t(f"{b}.classify.btn.none"), lambda: self.assign(None)),
            "reset": self._button(t(f"{b}.classify.btn.reset"), self.reset),
            "review": self._button(t(f"{b}.classify.btn.review"), self.review_next),
            "next": self._button(t(f"{b}.classify.btn.next"), self.next_unreviewed),
            "review_all": self._button(t(f"{b}.classify.review_all", n=0), self.review_all),
        }
        self._row(*list(self.buttons.values())[:2])
        self._row(*list(self.buttons.values())[2:])
        self._key("Return", self.review_next)
        self._key("N", self.next_unreviewed)
        self.entries: list[cl.Entry] = []
        self.rows: list[cl.Area] = []
        self._watched: Any = None
        self._styled: Any = None
        self.refresh()

    # ---- what the catalogue declares --------------------------------------------------------------------------------

    def polygons(self) -> Any:  # noqa: ANN401 - a QgsVectorLayer
        """The polygon layer whose class edits go to this draft (the catalogue's ``edits.draft``)."""
        for f in _catalogue(self.session, self.block).get("features") or ():
            if (f.get("edits") or {}).get("draft") == self.editor.draft and f.get("geometry") == "Polygon":
                return self.session.layer(self.block, str(f.get("name")))
        return None

    def _palette_table(self) -> Mapping[str, Any]:
        for f in _catalogue(self.session, self.block).get("features") or ():
            if f.get("draft") == self.editor.draft and f.get("geometry") == "none":
                return self.session.table(self.block, str(f.get("name")))
        return {"features": []}

    # ---- drawing ----------------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        """The palette, the counts, the inspector, the polygons' colours, as the session last read them."""
        super().refresh()
        if self.session is None:
            return
        rules = (self.editor.draft_entry or {}).get("rules") or {}
        entries = cl.palette(self._palette_table().get("features") or (), rules)
        if entries != self.entries:
            self.entries = entries
            self._styled = None  # the colours moved with the palette
            self._fill_palette()
        layer = self.polygons()
        if layer is not None and layer is not self._watched:
            self._watched = layer
            layer.selectionChanged.connect(self._selection_moved)  # a bound slot: gone with this widget (Q13)
        self.rows = cl.areas(_features(layer))
        if layer is not None and layer is not self._styled:
            self._styled = layer
            self._style(layer)
        n = cl.counts(self.rows)
        b = self.block
        self.counts.setText(self.words.t(f"{b}.classify.count", n=n.n, a=n.assigned, x=n.none, u=n.unclassified,
                                         r=n.reviewed))  # fmt: skip
        left = sum(1 for a in self.rows if not a.reviewed and a.assignment != "unclassified")
        self.buttons["review_all"].setText(self.words.t(f"{b}.classify.review_all", n=left))
        self.buttons["review_all"].setEnabled(self.editor.editable and left > 0)
        for name in ("none", "reset", "review", "next"):
            self.buttons[name].setEnabled(self.editor.editable)
        self._inspect()

    def _entry_name(self, entry_id: int | None) -> str:
        b = self.block
        if entry_id is None:
            return self.words.t(f"{b}.classify.none")
        found = next((e for e in self.entries if e.entry_id == entry_id), None)
        if found is None:
            return f"#{entry_id}"
        if not found.text and not found.printed:
            return self.words.t(f"{b}.classify.water")
        return " ".join(x for x in (found.printed, found.text) if x)

    def _fill_palette(self) -> None:
        self.palette.clear()
        for e in cl.match(self.entries, self.filter.text()):
            item = QListWidgetItem(self._entry_name(e.entry_id))
            item.setData(_ID, e.entry_id)
            if e.patch.startswith("data:image/png;base64,"):
                pixmap = QPixmap()
                pixmap.loadFromData(base64.b64decode(e.patch.split(",", 1)[1]))
                item.setIcon(QIcon(pixmap))
            self.palette.addItem(item)

    def _selection_moved(self, *_args: Any) -> None:  # noqa: ANN401 - the signal's sets
        try:
            self._inspect()
        except RuntimeError as err:  # a widget QGIS deleted meanwhile (no exception leaves a slot)
            self.editor.log.warning(f"{self.block}: the inspector: {err}")

    def _inspect(self) -> None:
        chosen = _ids(self.polygons())
        b = self.block
        if not chosen:
            self.inspector.setText(self.words.t(f"{b}.classify.sel_none"))
            return
        if len(chosen) > 1:
            self.inspector.setText(self.words.t(f"{b}.classify.sel_many", n=len(chosen)))
            return
        row = next((a for a in self.rows if a.id == chosen[0]), None)
        if row is None:
            return
        lines = [self.words.t(f"{b}.classify.sel_one", id=row.id, px=round(row.area_px))]
        what = (
            self.words.t(f"{b}.classify.unclassified")
            if row.assignment == "unclassified"
            else self._entry_name(row.entry_id)
        )
        if row.inherited and row.parent is not None:
            what += " · " + self.words.t(f"{b}.classify.inherited", id=row.parent)
        lines.append(what)
        if row.top:
            lines.append(self.words.t(f"{b}.classify.candidates"))
            lines += [f"  {self._entry_name(eid)} · {round(score * 100)} %" for eid, score in row.top]
        self.inspector.setText("\n".join(lines))

    def _style(self, layer: Any) -> None:  # noqa: ANN401 - a QgsVectorLayer
        """Each polygon in its entry's colour (no class: clear), a reviewed one outlined (the module docstring)."""
        cases = " ".join(
            f"WHEN \"entry_id\" = {e.entry_id} THEN '{e.color}'"
            for e in self.entries
            if e.entry_id is not None and e.color.startswith("#")
        )
        colour = f"CASE {cases} ELSE '#00000000' END" if cases else "'#00000000'"
        symbol = QgsFillSymbol.createSimple({"color": "0,0,0,0", "outline_color": "#303030", "outline_width": "0.2"})
        part = symbol.symbolLayer(0)
        part.setDataDefinedProperty(symbol_property("FillColor"), QgsProperty.fromExpression(colour))
        part.setDataDefinedProperty(
            symbol_property("StrokeWidth"), QgsProperty.fromExpression('if("reviewed", 0.8, 0.2)')
        )
        symbol.setOpacity(0.6)
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))
        layer.triggerRepaint()

    # ---- decisions --------------------------------------------------------------------------------------------------

    def selected(self) -> list[int]:
        """The selected polygons' ids."""
        return _ids(self.polygons())

    def assign(self, entry_id: int | None) -> bool:
        """The selected polygons take ``entry_id`` (None: no matching symbol)."""
        ids = self.selected()
        return bool(ids) and self.editor.decide(cl.assign(ids, entry_id, draft=self.editor.draft_entry))

    def reset(self) -> bool:
        """The model's choice back on the selected polygons."""
        ids = self.selected()
        return bool(ids) and self.editor.decide(cl.reset(ids, draft=self.editor.draft_entry))

    def next_unreviewed(self) -> int | None:
        """Select the next polygon with a class not reviewed (after the selected one) and zoom to it."""
        chosen = self.selected()
        sid = cl.next_unreviewed(self.rows, after=max(chosen) if chosen else None)
        layer = self.polygons()
        if sid is None or layer is None:
            if sid is None:
                self.say(self.words.t(f"{self.block}.classify.nothing_left"))
            return sid
        layer.selectByIds([f.id() for f in layer.getFeatures() if f["fid_server"] == sid])
        canvas = self._canvas()
        if canvas is not None:
            canvas.zoomToSelected(layer)
        return sid

    def review_next(self) -> None:
        """The selected polygons Reviewed, then the next one not reviewed."""
        ids = self.selected()
        unclassified = [a.id for a in self.rows if a.id in ids and a.assignment == "unclassified"]
        if unclassified:
            self.say(self.words.t(f"{self.block}.classify.review_unclassified"))
            return
        if ids and self.editor.decide(cl.review(ids, draft=self.editor.draft_entry)):
            self.rows = [a._replace(reviewed=a.reviewed or a.id in ids) for a in self.rows]
        self.next_unreviewed()

    def review_all(self) -> bool:
        """Every polygon with a class Reviewed (one Undo takes it back)."""
        return self.editor.decide(cl.review_all())


def _features(layer: Any) -> list[dict[str, Any]]:  # noqa: ANN401 - a QgsVectorLayer or None
    """A read layer's features as the server's (id and properties; no geometry needed here)."""
    if layer is None:
        return []
    names = layer.fields().names()
    out = []
    request = QgsFeatureRequest()
    request.setFlags(Qgis.FeatureRequestFlag.NoGeometry)
    for f in layer.getFeatures(request):
        props = {n: (None if is_null(f[n]) else f[n]) for n in names}
        sid = props.pop("fid_server", None)
        out.append({"id": sid, "properties": props})
    return out
