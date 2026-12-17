# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The legend's editors under the generic panel (C4.3), by the step's declared editor kind: ``legend_areas`` (Stage
1), ``legend_pairs`` (Stage 2: its symbols and descriptions, and its entries) and ``legend_tree`` (Stage 3). The plugin
names no block: each widget finds its layers by what the catalogue declares, and every word is the server's
(``legend.*``, the site's own); the plugin's own are its tools'.

**Areas** (``legend_areas``): Draw area drags out a box (``editing.tools.RectangleTool``) added to the areas' layer as
one native edit (the server rounds it outward); QGIS's Vertex tool and Move Feature reshape one, Delete deletes the
selection: each gesture one change-set.

**Symbols and descriptions** (``legend_pairs``, the ``pairs`` draft's two layers under one queue): Draw symbol and
Draw description drag out boxes on their layers; Link (``editing.tools.PickTool``): the symbols selected, a click on
their description; Detach; Delete (the selected symbols and descriptions as ONE ``delete`` of the draft); each symbol
is drawn joined to its description by a line (a geometry generator); Clear and start over, asked first, with its own
Undo and Redo of the whole clearing (``.../clear/undo``, ``redo``; once a draft moved past it, the draft's own Undo).
While the reading Run works, its status card stands here (``core.legend.agent_card``) and the drafts are read-only.

**Entries** (``legend_pairs``, the ``review`` draft): the entries as the server joins them (``GET .../layers/review``),
by class or what is left to fix, each with its symbol's own pixels (the patch atlas); the inspector of the selected
one (its text, class and index, its description, Reviewed); Reviewed and the next (Enter), the next not reviewed (N),
Review all. A review op's reply patches the list; any other move reads it again.

**The tree** (``legend_tree``): a Qt tree over the ``tree`` draft's rows (``core.tree.TreeModel``; ``GET
.../layers/tree`` once, then each reply's rows and facts): sections, age brackets, groups, entries with their symbols as
icons; drag and drop is a ``move`` the vocabulary allows (a refused drop never leaves the widget), as are Move to… and
up and down; a flat mode «As printed»; the inspector's form generated from the vocabulary; Reviewed and the next,
the next with a check, Reset, Delete; the three add dialogs (an entry's symbol cut by a box on the legend picture or
the sheet, or an image file); the boxes of the tree's entries on the legend picture, selected with the node.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from qgis.core import (
    Qgis,
    QgsFeature,
    QgsGeometry,
    QgsGeometryGeneratorSymbolLayer,
    QgsLineSymbol,
    QgsRectangle,
)
from qgis.PyQt.QtCore import QItemSelectionModel, QMimeData, Qt
from qgis.PyQt.QtGui import QIcon, QImage, QPixmap, QStandardItem, QStandardItemModel
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTreeView,
    QWidget,
)

from ..compat import exec_dialog, is_null
from ..core import features as feats
from ..core import legend as lg
from ..core import tree as tr
from ..core.words import Words
from ..editing.tools import PickTool, RectangleTool
from ..geoved_client import ApiError, new_key
from ..layers.factory import vector_layer
from .editors import EditorBase

__all__ = ["LegendAreasWidget", "LegendEntriesWidget", "LegendPairsWidget", "LegendTreeWidget", "legend_widget"]

_ID = Qt.ItemDataRole.UserRole


def _catalogue(session: Any, block: str) -> Mapping[str, Any]:  # noqa: ANN401 - a MapSession
    state = None if session is None else session.server.state
    return {} if state is None else state.blocks.get(block) or {}


def _revs(view: Mapping[str, Any], drafts: Sequence[str]) -> tuple[int, ...]:
    return tuple(int(((view.get("drafts") or {}).get(d) or {}).get("rev") or 0) for d in drafts)


def _pixmap(uri: str) -> QPixmap | None:
    """A PNG or JPEG data URI as a pixmap, or None."""
    if not uri.startswith("data:image/") or "," not in uri:
        return None
    pixmap = QPixmap()
    return pixmap if pixmap.loadFromData(base64.b64decode(uri.split(",", 1)[1])) else None


class _LegendBase(EditorBase):
    """What the legend's widgets share: the session, a button row, boxes drawn on a layer, the block's view."""

    def __init__(self, editor: Any, words: Words, iface: Any, session: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        self.session = session
        super().__init__(editor, words, iface, parent)
        if session is not None:
            session.block_changed.connect(self._block_moved)

    def _block_moved(self, block: str, view: Any) -> None:  # noqa: ANN401 - a BlockView
        if block == self.block:
            try:
                self.on_block(view)
            except RuntimeError as err:  # a widget QGIS deleted meanwhile (no exception leaves a slot)
                self.editor.log.warning(f"{self.block}: {err}")

    def on_block(self, view: Mapping[str, Any]) -> None:
        """The block's newest view (the widgets that read it redraw)."""

    def view(self) -> Mapping[str, Any]:
        """The block's view as last read."""
        return {} if self.session is None else self.session.blocks.get(self.block) or {}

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

    def add_box(self, bounds: Sequence[float], name: str | None = None) -> bool:
        """A box ``[X0, Y0, X1, Y1]`` (the plane) added to the layer ``name`` of the editor as one native edit (the
        layer's declared edits make its op); False when the layer takes no edit now."""
        layer = self.editor.layer_of(name)
        if layer is None or not layer.isEditable() or not self.editor.editable:
            self.say(self.words.t("plugin.sync.locked" if layer is not None else "plugin.sync.loading"))
            return False
        x0, y0, x1, y1 = (float(v) for v in bounds)
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromRect(QgsRectangle(x0, y0, x1, y1)))
        layer.beginEditCommand("box")
        layer.addFeature(feature)
        layer.endEditCommand()
        return True

    def draw(self, name: str | None = None) -> RectangleTool | None:
        """Drag out a box on the main canvas, added to the layer ``name`` (None without a canvas: a test adds)."""
        canvas = self._canvas()
        if canvas is None:
            return None
        self.tool = RectangleTool(canvas, lambda bounds: self.add_box(bounds, name))
        self.tool.short.connect(lambda: self.say(self.words.t("plugin.ed.short")))
        canvas.setMapTool(self.tool)
        return self.tool

    def delete_selected(self, name: str | None = None) -> bool:
        """Delete the layer's selected features: one gesture, as QGIS's own Delete makes."""
        layer = self.editor.layer_of(name)
        if layer is None or not layer.selectedFeatureCount() or not layer.isEditable():
            return False
        layer.beginEditCommand("delete")
        layer.deleteSelectedFeatures()
        layer.endEditCommand()
        return True


class LegendAreasWidget(_LegendBase):
    """Stage 1's areas (the module docstring)."""

    def __init__(self, editor: Any, words: Words, iface: Any, session: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(editor, words, iface, session, parent)
        t = words.t
        self.heading = QLabel()
        self.layout_.addWidget(self.heading)
        self.buttons = {
            "area": self._button(t("legend.tool.area"), self.draw, t("legend.tool.area.help")),
            "vertex": self._button(t("plugin.ed.tool.vertex"), lambda: self._qgis_tool("actionVertexTool")),
            "delete": self._button(t("legend.btn.delete_selected"), self.delete_selected, t("legend.key.delete_areas")),
        }
        self._row(*self.buttons.values())
        self.refresh()

    def refresh(self) -> None:
        """The count, the buttons on while the editor takes a gesture."""
        super().refresh()
        n = len(self.editor.features())
        self.heading.setText(self.words.t("legend.areas.heading", n=n) if n else self.words.t("legend.areas.empty"))
        for button in self.buttons.values():
            button.setEnabled(self.editor.editable)


class LegendPairsWidget(_LegendBase):
    """Stage 2's symbols and descriptions, the Clear and the reading Run's card (the module docstring)."""

    def __init__(self, editor: Any, words: Words, iface: Any, session: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(editor, words, iface, session, parent)
        t = words.t
        self.symbols_name = editor.parts[0].name
        self.descriptions_name = editor.parts[1].name if len(editor.parts) > 1 else editor.parts[0].name
        self.counts = QLabel()
        self.counts.setWordWrap(True)
        self.layout_.addWidget(self.counts)
        self.card = QLabel()
        self.card.setWordWrap(True)
        self.card.setVisible(False)
        self.layout_.addWidget(self.card)
        self.buttons = {
            "symbol": self._button(
                t("legend.tool.symbol"), lambda: self.draw(self.symbols_name), t("legend.tool.symbol.help")
            ),  # fmt: skip
            "description": self._button(
                t("legend.tool.description"),
                lambda: self.draw(self.descriptions_name),
                t("legend.tool.description.help"),
            ),  # fmt: skip
            "link": self._button(t("legend.btn.link"), self.link_tool, t("legend.btn.link_title")),
            "detach": self._button(t("legend.btn.detach"), self.detach, t("legend.btn.detach_title")),
            "delete": self._button(t("legend.btn.delete_selected"), self.delete, t("legend.key.delete_pairs")),
            "vertex": self._button(t("plugin.ed.tool.vertex"), lambda: self._qgis_tool("actionVertexTool")),
        }
        self._row(*list(self.buttons.values())[:3])
        self._row(*list(self.buttons.values())[3:])
        self.clear_buttons = {
            "clear": self._button(t("legend.clear.button"), self.clear, t("legend.clear.title_hint")),
            "undo": self._button(t("kit.undo"), lambda: self.move_clear("undo"), t("legend.clear.undo")),
            "redo": self._button(t("kit.redo"), lambda: self.move_clear("redo")),
        }
        self._row(*self.clear_buttons.values())
        #: Asks the Clear's question: True to clear (a test answers it).
        self.ask = self._ask
        #: The clearing a Redo would do again (after its Undo), or None.
        self.redo_token: str | None = None
        self.job: lg.LiveJob | None = None
        self._linked: Any = None
        self.refresh()
        self.on_block(self.view())

    # ---- drawing ----------------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        """The counts, the buttons, the links drawn (once the layers are open)."""
        super().refresh()
        counts = (self.view().get("extras") or {}).get("counts") or {}
        w = self.words
        line = [w.t("legend.count.symbols", n=int(counts.get("symbols") or 0)),
                w.t("legend.count.descriptions", n=int(counts.get("descriptions") or 0))]  # fmt: skip
        if counts.get("unresolved"):
            line.append(w.t("legend.count.unresolved", n=int(counts["unresolved"])))
        if counts.get("unused"):
            line.append(w.t("legend.count.unused", n=int(counts["unused"])))
        self.counts.setText(" · ".join(line))
        on = self.editor.editable
        for button in self.buttons.values():
            button.setEnabled(on)
        cleared = (self.view().get("extras") or {}).get("cleared")
        self.clear_buttons["clear"].setEnabled(on)
        self.clear_buttons["undo"].setVisible(bool(cleared))
        self.clear_buttons["redo"].setVisible(bool(self.redo_token) and not cleared)
        self._draw_links()

    def _draw_links(self) -> None:
        """Each symbol joined to its description by a line (a geometry generator over the symbols' layer)."""
        symbols, descriptions = self.editor.layer_of(self.symbols_name), self.editor.layer_of(self.descriptions_name)
        if symbols is None or descriptions is None or self._linked is symbols:
            return
        self._linked = symbols
        expr = (
            'if("description_id" IS NULL, NULL, make_line(centroid($geometry), centroid(geometry(get_feature('
            f"'{descriptions.id()}', 'fid_server', \"description_id\")))))"
        )
        generator = QgsGeometryGeneratorSymbolLayer.create({"geometryModifier": expr})
        generator.setSymbolType(Qgis.SymbolType.Line)
        generator.setSubSymbol(QgsLineSymbol.createSimple({"color": "#e7298a", "width": "0.4", "line_style": "dash"}))
        renderer = symbols.renderer()
        symbol = renderer.symbol() if hasattr(renderer, "symbol") else None
        if symbol is not None:
            symbol.appendSymbolLayer(generator)
        else:  # a categorized renderer: every category's symbol draws it
            for category in getattr(renderer, "categories", lambda: [])():
                category.symbol().appendSymbolLayer(generator.clone())
        symbols.triggerRepaint()

    # ---- the reading Run's card --------------------------------------------------------------------------------------

    def on_block(self, view: Mapping[str, Any]) -> None:
        """The card while the reading Run works (its job read off the map's pulse, else once by its id)."""
        agent = (view.get("extras") or {}).get("agent") or {}
        job_id = agent.get("job_id") if isinstance(agent, Mapping) else None
        live = isinstance(agent, Mapping) and bool(agent.get("live")) and isinstance(job_id, str) and bool(job_id)
        if not live:
            self.card.setVisible(False)
            self.refresh()
            return
        found = next((j for j in (self.session.jobs if self.session else ()) if j.get("job_id") == job_id), None)
        if found is not None:
            self.show_job(found)
        elif self.session is not None and isinstance(job_id, str):
            self.session.job(job_id, self.show_job)
        self.refresh()

    def show_job(self, job: Mapping[str, Any]) -> None:
        """Draw the card for the Run's job ``job`` (a ``JobView``)."""
        self.job = lg.LiveJob.of(job)
        counts = (self.view().get("extras") or {}).get("counts") or {}
        card = lg.agent_card(self.job, self.words, symbols=int(counts.get("symbols") or 0),
                             descriptions=int(counts.get("descriptions") or 0))  # fmt: skip
        marks = {"done": "✓", "now": "▸", "later": "·"}
        lines = [f"{card.title} · {card.clock}", *(f"{marks[s]} {w}" for w, s in card.steps)]
        lines += [x for x in (card.so_far, card.hint) if x]
        self.card.setText("\n".join(lines))
        self.card.setVisible(self.job is not None and self.job.live)

    # ---- the tools ----------------------------------------------------------------------------------------------------

    def link_tool(self) -> PickTool | None:
        """Link: the selected symbols go to the description clicked next."""
        canvas, layer = self._canvas(), self.editor.layer_of(self.descriptions_name)
        if not self.editor.selected(self.symbols_name):
            self.say(self.words.t("legend.link.pick_symbol"))
        if canvas is None or layer is None:
            return None
        self.tool = PickTool(canvas, layer, self.link)
        self.tool.missed.connect(lambda: self.say(self.words.t("plugin.ed.missed")))
        canvas.setMapTool(self.tool)
        return self.tool

    def link(self, description_id: int, symbol_ids: Sequence[int] | None = None) -> bool:
        """The symbols (``symbol_ids``, else the selected ones) given to ``description_id``."""
        ids = list(symbol_ids) if symbol_ids is not None else self.editor.selected(self.symbols_name)
        if not ids:
            self.say(self.words.t("legend.link.pick_symbol"))
            return False
        return bool(self.editor.decide(lg.link(ids, description_id)))

    def detach(self, symbol_ids: Sequence[int] | None = None) -> bool:
        """The symbols (``symbol_ids``, else the selected ones) left without a description."""
        ids = list(symbol_ids) if symbol_ids is not None else self.editor.selected(self.symbols_name)
        return bool(ids) and bool(self.editor.decide(lg.detach(ids)))

    def delete(self, ids: Sequence[int] | None = None) -> bool:
        """The rows ``ids`` (else the selected symbols and descriptions) deleted as ONE change of the draft."""
        if ids is None:
            ids = self.editor.selected(self.symbols_name) + self.editor.selected(self.descriptions_name)
        if not ids:
            return False
        return bool(self.editor.decide([{"op": {"type": "delete", "ids": sorted({int(i) for i in ids})}}]))

    # ---- the Clear ----------------------------------------------------------------------------------------------------

    def _ask(self) -> bool:
        title, body, ok = lg.clear_question(self.view(), self.words)
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(body)
        go = box.addButton(ok, QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        exec_dialog(box)
        return box.clickedButton() == go

    def clear(self) -> bool:
        """Clear and start over (asked first): Stage 2 and the tree emptied as one clearing."""
        if self.session is None or not self.editor.editable or not self.ask():
            return False
        api, map_id, block = self.session.api, self.session.map_id, self.block
        self.redo_token = None
        self.session.act("clear", lambda: api.blocks_clear(map_id, block, json={}))
        return True

    def move_clear(self, move: str) -> None:
        """Undo (``undo``) or Redo (``redo``) the whole clearing; once a draft moved past it, its own Undo."""
        if self.session is None:
            return
        token = (self.view().get("extras") or {}).get("cleared") if move == "undo" else self.redo_token
        if not token:
            return
        api, map_id, block = self.session.api, self.session.map_id, self.block

        def run(_task: Any) -> Any:  # noqa: ANN401
            return api.blocks_clear_move(map_id, block, move, json={"token": token})

        def done(_reply: Any) -> None:  # noqa: ANN401
            self.redo_token = token if move == "undo" else None
            self.session.refresh()
            self.refresh()

        def failed(error: BaseException) -> None:
            self.redo_token = None
            if isinstance(error, ApiError) and error.code == "clear_moved" and move == "undo":
                self.editor.undo()  # the clearing is behind an edit: Undo goes to the draft, as always
            else:
                self.editor._say_error(error)
            self.refresh()

        self.session.tasks.start(f"field44: {move} the clear", run, done=done, failed=failed)


class LegendEntriesWidget(_LegendBase):
    """Stage 2's entries (the module docstring); ``editor`` the ``review`` draft's (ops alone)."""

    #: The drafts whose moves change what the entries read.
    READS = ("areas", "pairs", "review")

    def __init__(self, editor: Any, words: Words, iface: Any, session: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(editor, words, iface, session, parent)
        t = words.t
        self.heading = QLabel()
        self.layout_.addWidget(self.heading)
        self.show_combo = QComboBox()
        self.show_combo.currentIndexChanged.connect(lambda _i: self._fill())
        self.layout_.addWidget(self.show_combo)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.itemSelectionChanged.connect(self._chosen)
        self.layout_.addWidget(self.list)
        self.partner = QLabel()
        self.partner.setWordWrap(True)
        self.layout_.addWidget(self.partner)
        form = QFormLayout()
        self.text = QLineEdit()
        self.text.setPlaceholderText(t("legend.text.placeholder"))
        self.text.editingFinished.connect(self._text_done)
        self.cls = QComboBox()
        self.cls.activated.connect(lambda _i: self.set_class(self.cls.currentData()))
        self.index = QLineEdit()
        self.index.setPlaceholderText(t("legend.index.placeholder"))
        self.index.editingFinished.connect(self._index_done)
        form.addRow(t("legend.field.text"), self.text)
        form.addRow(t("legend.field.class"), self.cls)
        form.addRow(t("legend.field.index"), self.index)
        self.layout_.addLayout(form)
        self.buttons = {
            "review": self._button(t("legend.btn.review"), self.review_next, t("legend.btn.review_title")),
            "unreview": self._button(t("legend.btn.unreview"), lambda: self.review(False), t("legend.btn.unreview_title")),
            "next": self._button(t("legend.btn.next"), self.next_entry, t("legend.btn.next_title")),
            "review_all": self._button(t("legend.btn.review_all", n=0), self.review_all, t("legend.btn.review_all_title")),
        }  # fmt: skip
        self._row(*self.buttons.values())
        self._key("Return", self.review_next)
        self._key("N", self.next_entry)
        self.entries: list[lg.Entry] = []
        self.classes: list[str] = []
        self.atlas: Mapping[str, Any] = {}
        self._atlas_image: QImage | None = None
        self._read_at: tuple[int, ...] | None = None
        self._reading = False
        self._atlas_at: int | None = None
        editor.answered.connect(self._answered)
        self.read()

    # ---- reading ------------------------------------------------------------------------------------------------------

    def read(self) -> None:
        """Read the entries again (the block's ``review`` layer); one read at a time, again after it if they moved."""
        if self.session is None or self._reading:
            return
        self._reading = True
        at = _revs(self.view(), self.READS)

        def done(payload: Any) -> None:  # noqa: ANN401 - the review layer
            self._reading = False
            self._read_at = at
            self.classes = [str(c) for c in payload.get("classes") or ()]
            self.entries = lg.entries(payload)
            self._fill()
            if _revs(self.view(), self.READS) != at:
                self.read()

        def failed(error: BaseException) -> None:
            self._reading = False
            self.editor._say_error(error)

        self.session.site_layer(self.block, "review", done, failed)
        pairs = _revs(self.view(), ("pairs",))[0]
        if self._atlas_at != pairs:
            self._atlas_at = pairs
            self.session.site_layer(self.block, "patches", self._atlas_read, lambda _e: None)

    def _atlas_read(self, payload: Any) -> None:  # noqa: ANN401 - the patches layer
        self.atlas = payload if isinstance(payload, Mapping) else {}
        uri = str(self.atlas.get("atlas") or "")
        pixmap = _pixmap(uri)
        self._atlas_image = None if pixmap is None else pixmap.toImage()
        self._fill()

    def on_block(self, view: Mapping[str, Any]) -> None:
        """The drafts moved elsewhere (or by Stage 2's boxes): read the entries again."""
        if _revs(view, self.READS) != self._read_at:
            self.read()

    def _answered(self, reply: Any) -> None:  # noqa: ANN401 - a change-set's reply
        extra = reply.get("extra") if isinstance(reply, Mapping) else None
        items = extra if isinstance(extra, list) else [extra] if isinstance(extra, Mapping) else []
        if any(isinstance(i, Mapping) and i.get("entries") for i in items):
            self.entries = lg.patched(self.entries, [i for i in items if isinstance(i, Mapping)])
            revs = list(_revs(self.view(), self.READS))
            revs[2] = int(reply.get("rev") or revs[2])
            self._read_at = tuple(revs)
            self._fill()
        else:
            self.read()

    # ---- drawing ------------------------------------------------------------------------------------------------------

    def _icon(self, entry: lg.Entry) -> QIcon | None:
        rect = lg.atlas_rect(self.atlas, entry.box)
        if rect is None or self._atlas_image is None:
            return None
        return QIcon(QPixmap.fromImage(self._atlas_image.copy(*rect)))

    def _name(self, entry: lg.Entry) -> str:
        parts = [f"{entry.reading_index + 1}."]
        if entry.printed:
            parts.append(entry.printed)
        parts.append(entry.text or self.words.t("legend.review.no_text"))
        if entry.reviewed:
            parts.append("✓")
        return " ".join(parts)

    def _fill(self) -> None:
        t = self.words.t
        chosen = set(self.chosen())
        shown = self.show_combo.currentData()
        self.show_combo.blockSignals(True)
        self.show_combo.clear()
        self.show_combo.addItem(t("legend.review.heading"), "")
        self.show_combo.addItem(t("legend.tree.col.issues"), "fix")
        for cls in [*self.classes]:
            self.show_combo.addItem(t(f"legend.cls.{cls}"), cls)
        self.show_combo.addItem(t("legend.cls.none"), "none")
        at = self.show_combo.findData(shown)
        self.show_combo.setCurrentIndex(max(0, at))
        self.show_combo.blockSignals(False)
        self.cls.clear()
        self.cls.addItem(t("legend.cls.option_none"), None)
        for cls in self.classes:
            self.cls.addItem(t(f"legend.cls.{cls}"), cls)
        which = self.show_combo.currentData()
        rows = self.entries
        if which == "fix":
            rows = lg.left_to_fix(rows)
        elif which == "none":
            rows = [e for e in rows if e.cls is None]
        elif which:
            rows = [e for e in rows if e.cls == which]
        self.list.blockSignals(True)
        self.list.clear()
        for entry in rows:
            item = QListWidgetItem(self._name(entry))
            item.setData(_ID, entry.symbol_id)
            icon = self._icon(entry)
            if icon is not None:
                item.setIcon(icon)
            self.list.addItem(item)
            item.setSelected(entry.symbol_id in chosen)
        self.list.blockSignals(False)
        done = sum(1 for e in self.entries if e.reviewed)
        self.heading.setText(t("legend.review.count", r=done, n=len(self.entries)) if self.entries
                             else t("legend.review.empty"))  # fmt: skip
        left = sum(1 for e in self.entries if e.complete and not e.reviewed)
        self.buttons["review_all"].setText(t("legend.btn.review_all", n=left))
        self.buttons["review_all"].setEnabled(self.editor.editable and left > 0)
        self._inspect()

    def refresh(self) -> None:
        """The sync line and the buttons."""
        super().refresh()
        for name in ("review", "unreview", "next"):
            if hasattr(self, "buttons"):
                self.buttons[name].setEnabled(self.editor.editable)

    # ---- the inspector ------------------------------------------------------------------------------------------------

    def chosen(self) -> list[int]:
        """The selected entries' symbol ids."""
        return [int(it.data(_ID)) for it in self.list.selectedItems()] if hasattr(self, "list") else []

    def choose(self, symbol_id: int | None) -> None:
        """Select the entry ``symbol_id`` (its list shown whole when it is not in the one shown)."""
        if symbol_id is None:
            return
        for _ in range(2):
            for i in range(self.list.count()):
                item = self.list.item(i)
                if item is not None and item.data(_ID) == symbol_id:
                    self.list.clearSelection()
                    item.setSelected(True)
                    self.list.setCurrentItem(item)
                    return
            self.show_combo.setCurrentIndex(0)

    def entry(self) -> lg.Entry | None:
        """The one entry selected, or None."""
        ids = self.chosen()
        return next((e for e in self.entries if e.symbol_id == ids[0]), None) if len(ids) == 1 else None

    def _chosen(self) -> None:
        self._inspect()
        pairs = None if self.session is None else self.session.editor_of(self.block, "pairs")
        if pairs is not None and hasattr(pairs, "select"):
            pairs.select(self.chosen())

    def _inspect(self) -> None:
        entry = self.entry()
        t = self.words.t
        for w in (self.text, self.cls, self.index):
            w.setEnabled(entry is not None and self.editor.editable)
        if entry is None:
            many = len(self.chosen())
            self.partner.setText(t("legend.review.more_selected", n=many) if many > 1 else "")
            return
        self.text.setText(entry.text or "")
        self.text.setEnabled(entry.complete and self.editor.editable)
        self.index.setText(entry.printed or "")
        at = self.cls.findData(entry.cls)
        self.cls.setCurrentIndex(max(0, at))
        if entry.description_id is None:
            self.partner.setText(t("legend.symbol.unresolved"))
        else:
            self.partner.setText(
                f"{t('legend.symbol.belongs')} {t('legend.description.title', n=entry.description_id)}"
            )

    def _text_done(self) -> None:
        entry = self.entry()
        if entry is not None and entry.complete and self.text.text() != (entry.text or ""):
            self.set_text(self.text.text())

    def _index_done(self) -> None:
        entry = self.entry()
        if entry is not None and self.index.text() != (entry.printed or ""):
            self.set_index(self.index.text())

    def set_text(self, text: str) -> bool:
        """The selected entry's own text."""
        entry = self.entry()
        return entry is not None and bool(self.editor.decide(lg.set_text(entry.symbol_id, text)))

    def set_index(self, index: str) -> bool:
        """The selected entry's own index."""
        entry = self.entry()
        return entry is not None and bool(self.editor.decide(lg.set_index(entry.symbol_id, index)))

    def set_class(self, cls: str | None) -> bool:
        """The selected entries' class."""
        ids = self.chosen()
        return bool(ids) and bool(self.editor.decide(lg.set_class(ids, cls)))

    def review(self, reviewed: bool = True) -> bool:
        """The Reviewed mark on the selected complete entries."""
        ids = [e.symbol_id for e in self.entries if e.symbol_id in self.chosen() and (e.complete or not reviewed)]
        if not ids:
            self.say(self.words.t("legend.flash.link_first" if self.chosen() else "legend.flash.select_entry"))
            return False
        return bool(self.editor.decide(lg.review(ids, reviewed=reviewed)))

    def review_next(self) -> None:
        """The selected entries Reviewed, then the next not reviewed."""
        ids = self.chosen()
        if self.review(True):
            self.entries = [e._replace(reviewed=e.reviewed or e.symbol_id in ids) for e in self.entries]
        self.next_entry()

    def next_entry(self) -> int | None:
        """Select the next entry not reviewed (after the selected one)."""
        ids = self.chosen()
        sid = lg.next_entry(self.entries, after=ids[-1] if ids else None)
        if sid is None:
            self.say(self.words.t("legend.flash.all_reviewed"))
        self.choose(sid)
        return sid

    def review_all(self) -> bool:
        """Every complete entry Reviewed (one Undo takes it back)."""
        return bool(self.editor.decide(lg.review_all()))


class _TreeItems(QStandardItemModel):
    """The tree's items; a drop is the widget's ``move`` (refused before it leaves when the vocabulary says no)."""

    def __init__(self, widget: LegendTreeWidget) -> None:
        super().__init__()
        self.widget = widget

    def supportedDropActions(self) -> Any:  # noqa: ANN401, N802 - Qt's
        """Moves only."""
        return Qt.DropAction.MoveAction

    def dropMimeData(self, data: QMimeData, action: Any, row: int, column: int, parent: Any) -> bool:  # noqa: ANN401, N802
        """A drop: the selection goes under the item dropped on (or at ``row`` among ``parent``'s children)."""
        try:
            target = self.itemFromIndex(parent) if parent is not None and parent.isValid() else None
            if target is None:
                return False
            after = before = None
            if 0 < row <= target.rowCount():
                child = target.child(row - 1)
                after = None if child is None else child.data(_ID)
            elif row == 0 and target.rowCount():
                child = target.child(0)
                before = None if child is None else child.data(_ID)
            self.widget.drop(self.widget.selected_ids(), int(target.data(_ID)), after=after, before=before)
        except (RuntimeError, ValueError, TypeError) as err:  # no exception leaves a Qt override
            self.widget.editor.log.warning(f"the tree's drop: {err}")
        return False  # the reply rebuilds the tree: Qt moves nothing itself


class LegendTreeWidget(_LegendBase):
    """Stage 3's tree (the module docstring); ``editor`` the ``tree`` draft's (ops alone)."""

    def __init__(self, editor: Any, words: Words, iface: Any, session: Any, parent: QWidget | None = None) -> None:  # noqa: ANN401
        super().__init__(editor, words, iface, session, parent)
        t = words.t
        self.mode = QComboBox()
        self.mode.addItem(t("legend.tree.view.tree"), "tree")
        self.mode.addItem(t("legend.tree.view.printed"), "printed")
        self.mode.currentIndexChanged.connect(lambda _i: self._fill())
        self.counts = QLabel()
        self.counts.setWordWrap(True)
        top = QHBoxLayout()
        top.addWidget(self.mode)
        top.addWidget(self.counts, 1)
        self.layout_.addLayout(top)
        self.items = _TreeItems(self)
        self.view_ = QTreeView()
        self.view_.setModel(self.items)
        self.view_.setHeaderHidden(True)
        self.view_.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.view_.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.view_.setMinimumHeight(220)
        self.view_.selectionModel().selectionChanged.connect(lambda *_a: self._chosen())
        self.layout_.addWidget(self.view_)
        self.form = QFormLayout()
        self.form_box = QWidget()
        self.form_box.setLayout(self.form)
        self.layout_.addWidget(self.form_box)
        self.controls: dict[str, Any] = {}
        self.move_to = QComboBox()
        self.move_to.activated.connect(lambda _i: self._move_to())
        self.buttons = {
            "review": self._button(t("legend.tree.btn.review"), self.review_next, t("legend.tree.btn.review_title")),
            "next_issue": self._button(t("legend.tree.btn.next_issue"), self.next_issue,
                                       t("legend.tree.btn.next_issue_title")),
            "up": self._button("↑", lambda: self.step(-1), t("legend.tree.btn.up_title")),
            "down": self._button("↓", lambda: self.step(1), t("legend.tree.btn.down_title")),
            "reset": self._button(t("legend.tree.btn.reset"), self.reset, t("legend.tree.btn.reset_title")),
            "delete": self._button(t("legend.tree.btn.delete"), self.delete, t("legend.tree.btn.delete_title")),
            "entry": self._button(t("legend.tree.add.entry"), self.entry_dialog, t("legend.tree.add.entry_title")),
            "group": self._button(t("legend.tree.add.group"), self.group_dialog, t("legend.tree.add.group_title")),
            "interval": self._button(t("legend.tree.add.interval"), self.interval_dialog,
                                     t("legend.tree.add.interval_title")),
        }  # fmt: skip
        self._row(*list(self.buttons.values())[:4])
        self._row(*list(self.buttons.values())[4:6], self.move_to)
        self._row(*list(self.buttons.values())[6:])
        self._key("Return", self.review_next)
        self._key("N", self.next_issue)
        self._key("Del", self.delete)
        self.model = tr.TreeModel(())
        self.boxes: Any = None
        self._reading = False
        self._read_rev: int | None = None
        self._patched_rev: int | None = None
        self._pending_entry: dict[str, Any] = {}
        editor.answered.connect(self._answered)
        editor.replied.connect(self._moved)
        self.read()

    # ---- reading ------------------------------------------------------------------------------------------------------

    def read(self) -> None:
        """Read the tree whole (the block's ``tree`` layer: its rows, facts, images and vocabulary)."""
        if self.session is None or self._reading:
            return
        self._reading = True

        def done(payload: Any) -> None:  # noqa: ANN401 - the tree layer
            self._reading = False
            self.model = tr.TreeModel.of_layer(payload)
            self._read_rev = int(payload.get("rev") or 0)
            self._patched_rev = self._read_rev
            self._fill()
            rev = self.editor.sync.rev if self.editor.sync is not None else self._read_rev
            if rev > self._read_rev:
                self.read()

        def failed(error: BaseException) -> None:
            self._reading = False
            self.editor._say_error(error)

        self.session.site_layer(self.block, "tree", done, failed)

    def _answered(self, reply: Any) -> None:  # noqa: ANN401 - a change-set's (or an Undo's) reply
        if not isinstance(reply, Mapping):
            return
        extra = reply.get("extra")
        items = [i for i in (extra if isinstance(extra, list) else [extra]) if isinstance(i, Mapping)]
        features = (reply.get("features") or {}).get(self.editor.draft)
        with_facts = any(isinstance(i.get("facts"), Mapping) for i in items)
        unknown = any(  # a new entry's own symbol whose thumbnail the last read did not have
            isinstance(f, Mapping) and ((f.get("properties") or {}).get("symbol") or {}).get("source") == "image"
            and str(((f.get("properties") or {}).get("symbol") or {}).get("sha256")) not in self.model.images
            for f in (features or {}).get("upsert") or ()
        )  # fmt: skip
        if features is None or features.get("reload") or not with_facts or unknown:
            self.read()
            return
        self.model = self.model.patched(features, items)
        self._patched_rev = int(reply.get("rev") or 0)
        self._fill()

    def _moved(self) -> None:
        """The draft moved (a reply, a Run's rebase, an edit elsewhere): read it when no reply told it."""
        sync = self.editor.sync
        if sync is not None and sync.rev != self._patched_rev:
            self.read()

    # ---- drawing ------------------------------------------------------------------------------------------------------

    def _icon(self, node: tr.Node) -> QIcon | None:
        symbol = node.props.get("symbol")
        if not isinstance(symbol, Mapping):
            return None
        digest = symbol.get("sha256") if symbol.get("source") == "image" else symbol.get("thumb")
        uri = self.model.images.get(str(digest)) if digest else None
        pixmap = _pixmap(uri) if uri else None
        return None if pixmap is None else QIcon(pixmap)

    def _item(self, node: tr.Node) -> QStandardItem:
        text = tr.title(node, self.model, self.words)
        issues = self.model.issues(node)
        if issues:
            text += "  " + self.words.t("legend.tree.count.issues", n=len(issues))
        if node.reviewed:
            text += "  ✓"
        item = QStandardItem(text)
        item.setData(node.id, _ID)
        item.setEditable(False)
        item.setDragEnabled(node.kind != tr.SECTION)
        item.setDropEnabled(node.kind != tr.ENTRY)
        if issues:
            item.setToolTip(", ".join(self.words.first(f"legend.tree.issue.{i}", default=i) for i in issues))
        icon = self._icon(node)
        if icon is not None:
            item.setIcon(icon)
        return item

    def _fill(self) -> None:
        """The tree (or the flat list) as the model holds it, the selection kept by id."""
        chosen = set(self.selected_ids())
        self.items.clear()
        made: dict[str, QStandardItem] = {}
        if self.mode.currentData() == "printed":
            for node in self.model.printed():
                self.items.appendRow(self._item(node))
        else:
            for node, _depth in self.model.walk():
                item = self._item(node)
                above = made.get(node.parent or "")
                (above if above is not None else self.items.invisibleRootItem()).appendRow(item)
                made[node.key] = item
            self.view_.expandAll()
        self.select(chosen)
        counts = []
        entries = sum(1 for n in self.model.by_key.values() if n.kind == tr.ENTRY)
        if entries:
            counts.append(self.words.t("legend.tree.count.entries", n=entries))
        issues = sum(len(self.model.issues(n)) for n in self.model.by_key.values())
        if issues:
            counts.append(self.words.t("legend.tree.count.issues", n=issues))
        self.counts.setText(" · ".join(counts) if self.model.by_key else self.words.t("legend.tree.not_built"))
        self._boxes()
        self._inspect()

    def select(self, ids: Any) -> None:  # noqa: ANN401 - row ids
        """Select the nodes ``ids`` in the view."""
        wanted = {int(i) for i in ids}
        view_selection = self.view_.selectionModel()
        view_selection.clearSelection()
        flag = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        for item in self._all_items():
            if item.data(_ID) in wanted:
                view_selection.select(item.index(), flag)
                self.view_.scrollTo(item.index())

    def _all_items(self) -> list[QStandardItem]:
        out: list[QStandardItem] = []
        stack = [self.items.invisibleRootItem()]
        while stack:
            parent = stack.pop()
            for r in range(parent.rowCount()):
                child = parent.child(r)
                if child is not None:
                    out.append(child)
                    stack.append(child)
        return out

    def selected_ids(self) -> list[int]:
        """The selected nodes' row ids, in the tree's order."""
        if not hasattr(self, "view_"):
            return []
        rows = {int(self.items.itemFromIndex(i).data(_ID)) for i in self.view_.selectionModel().selectedIndexes()}
        return [n.id for n, _ in self.model.walk() if n.id in rows]

    def node(self) -> tr.Node | None:
        """The one node selected, or None."""
        ids = self.selected_ids()
        return self.model.by_id.get(ids[0]) if len(ids) == 1 else None

    # ---- the boxes on the picture -------------------------------------------------------------------------------------

    def _origin(self) -> float:
        """The plane X of the legend's picture (the block's boxes' picture in the frame: a separate legend image lies
        beside the sheet), 0 on the sheet."""
        if self.session is None:
            return 0.0
        picture = next((f.get("picture") for f in _catalogue(self.session, self.block).get("features") or ()
                        if f.get("picture") not in (None, "sheet")), None)  # fmt: skip
        for p in (self.session.frame or {}).get("pictures") or ():
            if isinstance(p, Mapping) and p.get("id") == picture:
                return float((p.get("origin_plane") or [0, 0])[0])
        return 0.0

    def _boxes(self) -> None:
        """The tree's entries' symbol and caption boxes as a read-only layer over the legend's picture."""
        if self.session is None:
            return
        dx = self._origin()
        features = []
        for node in self.model.by_key.values():
            if node.kind != tr.ENTRY:
                continue
            symbol = node.props.get("symbol")
            for role, box in (("symbol", symbol.get("box") if isinstance(symbol, Mapping) else None),
                              ("caption", node.props.get("description_box"))):  # fmt: skip
                if not isinstance(box, list) or len(box) != 4:
                    continue
                x0, y0, x1, y1 = (float(v) for v in box)
                ring = [[x0 + dx, -y0], [x1 + dx, -y0], [x1 + dx, -y1], [x0 + dx, -y1], [x0 + dx, -y0]]
                features.append({"id": 2 * node.id + (role == "caption"), "geometry": {"type": "Polygon",
                                                                                     "coordinates": [ring]},
                                 "properties": {"node_id": node.id, "role": role, "cls": node.props.get("cls")}})  # fmt: skip
        if not features:
            return
        path = self.session.dir / self.block / f"tree_boxes.{new_key()[:8]}.geojson"
        feats.write({"features": features}, path)
        self.boxes = vector_layer(path, f"{self.words.first(f'block.{self.block}', default=self.block)} · "
                                        f"{self.words.t('legend.tree.layer.symbols')}")  # fmt: skip
        self.session.show_layer(self.block, "tree_boxes", self.boxes, path)
        self.boxes.selectionChanged.connect(self._boxes_chosen)

    def _boxes_chosen(self, *_args: Any) -> None:  # noqa: ANN401 - the signal's sets
        try:
            if self.boxes is None:
                return
            ids = {int(f["node_id"]) for f in self.boxes.selectedFeatures() if not is_null(f["node_id"])}
            if ids and set(self.selected_ids()) != ids:
                self.select(ids)
        except RuntimeError as err:  # a layer QGIS deleted meanwhile (no exception leaves a slot)
            self.editor.log.warning(f"{self.block}: the boxes' selection: {err}")

    # ---- the inspector ------------------------------------------------------------------------------------------------

    def _chosen(self) -> None:
        try:
            self._inspect()
            ids = set(self.selected_ids())
            if self.boxes is not None:
                self.boxes.blockSignals(True)
                self.boxes.selectByIds([f.id() for f in self.boxes.getFeatures() if f["node_id"] in ids])
                self.boxes.blockSignals(False)
        except RuntimeError as err:
            self.editor.log.warning(f"{self.block}: the tree's selection: {err}")

    def _inspect(self) -> None:
        """The form of the one node selected (generated from the vocabulary), and where it may move to."""
        while self.form.rowCount():
            self.form.removeRow(0)
        self.controls = {}
        node = self.node()
        self.move_to.clear()
        self.move_to.addItem(self.words.t("legend.tree.move_to"), None)
        if node is None:
            return
        w = self.words
        for field in tr.form(node, self.model.vocabulary):
            if field.kind == "choice":
                combo = QComboBox()
                for value, word in field.choices:
                    combo.addItem(w.first(word, default=str(value)) if word else str(value or "—"), value)
                combo.setCurrentIndex(max(0, combo.findData(field.value)))
                combo.activated.connect(lambda _i, f=field, c=combo: self.set_values({f.name: c.currentData()}))
                control: Any = combo
            else:
                control = QLineEdit("" if field.value is None else str(field.value))
                if field.max_len:
                    control.setMaxLength(int(field.max_len))
                control.editingFinished.connect(lambda f=field, c=control: self._typed(f, c))
            control.setEnabled(self.editor.editable)
            self.controls[field.name] = control
            self.form.addRow(w.first(field.word, default=field.name), control)
        for target, _depth in self.model.walk():
            if target.id != node.id and self.model.refusal([node.id], target.id) is None:
                self.move_to.addItem(tr.title(target, self.model, w), target.id)

    def _typed(self, field: tr.Field, control: QLineEdit) -> None:
        if control.text() != ("" if field.value is None else str(field.value)):
            self.set_values({field.name: control.text()})

    def set_values(self, values: Mapping[str, Any]) -> bool:
        """The selected node's form values (by field name) sent as one ``set``."""
        node = self.node()
        if node is None:
            return False
        changes = tr.set_node(node, values)
        return bool(changes) and bool(self.editor.decide(changes))

    # ---- moves --------------------------------------------------------------------------------------------------------

    def drop(self, ids: Sequence[int], parent: int, *, after: int | None = None, before: int | None = None) -> bool:
        """The nodes ``ids`` under ``parent`` (after ``after`` or before ``before``, else last): sent when the
        vocabulary allows it, else refused here with why (the server never sees it)."""
        after = None if after in ids else after
        before = None if before in ids else before
        why = self.model.refusal(list(ids), parent)
        if why is not None:
            self.say(self.words.t(why))
            return False
        return bool(self.editor.decide(self.model.move(list(ids), parent, after=after, before=before)))

    def _move_to(self) -> None:
        target = self.move_to.currentData()
        if target is not None:
            self.drop(self.selected_ids(), int(target))

    def step(self, by: int) -> bool:
        """The one selected node one place up (``-1``) or down (``1``) among its siblings."""
        node = self.node()
        if node is None:
            return False
        siblings = self.model.children(node.parent)
        at = next((i for i, n in enumerate(siblings) if n.id == node.id), None)
        parent = self.model.by_key.get(node.parent or "")
        if at is None or parent is None or not 0 <= at + by < len(siblings):
            return False
        other = siblings[at + by]
        changes = (tr.move([node.id], parent.id, before=other.id) if by < 0
                   else tr.move([node.id], parent.id, after=other.id))  # fmt: skip
        return bool(self.editor.decide(changes))

    # ---- marks --------------------------------------------------------------------------------------------------------

    def review_next(self) -> None:
        """The selected nodes Reviewed, then the next not reviewed."""
        ids = self.selected_ids()
        if ids and self.editor.decide(tr.review(ids)):
            self.model = tr.TreeModel(
                [n._replace(reviewed=n.reviewed or n.id in ids) for n in self.model.by_key.values()],
                self.model.facts, self.model.vocabulary, self.model.images,
            )  # fmt: skip
        nxt = self.model.next_with(ids[-1] if ids else None, check=False)
        if nxt is None:
            self.say(self.words.t("legend.tree.flash.all_reviewed"))
        else:
            self.select([nxt])

    def next_issue(self) -> int | None:
        """Select the next node with a check."""
        ids = self.selected_ids()
        nxt = self.model.next_with(ids[-1] if ids else None, check=True)
        if nxt is None:
            self.say(self.words.t("legend.tree.flash.no_issues"))
        else:
            self.select([nxt])
        return nxt

    def reset(self) -> bool:
        """The selected nodes as the build makes them."""
        ids = self.selected_ids()
        return bool(ids) and bool(self.editor.decide(tr.reset(ids)))

    def delete(self) -> bool:
        """The selected nodes deleted (a section never)."""
        ids = self.selected_ids()
        if any(self.model.by_id[i].kind == tr.SECTION for i in ids):
            self.say(self.words.t("legend.tree.flash.section_stays"))
            return False
        return bool(ids) and bool(self.editor.decide(tr.delete(ids)))

    # ---- adding -------------------------------------------------------------------------------------------------------

    def _place(self) -> tuple[int, int | None] | None:
        """Where a new node goes: into the selected section or group, else after the selected node; None: nothing
        selected."""
        node = self.node()
        if node is None:
            self.say(self.words.t("legend.tree.flash.select_first"))
            return None
        if node.kind in (tr.SECTION, tr.GROUP):
            return node.id, None
        parent = self.model.by_key.get(node.parent or "")
        return (parent.id, node.id) if parent is not None else None

    def add_group(self, label: str, group: str | None = None, family: str | None = None) -> bool:
        """A new group where :meth:`_place` says."""
        where = self._place()
        if where is None or not label.strip():
            self.say(self.words.t("legend.tree.flash.name_required"))
            return False
        return bool(self.editor.decide(tr.add_group(where[0], label.strip(), group=group, family=family,
                                                    after=where[1])))  # fmt: skip

    def add_interval(self, older: str, younger: str, label: str | None = None) -> bool:
        """A new age bracket where :meth:`_place` says."""
        where = self._place()
        if where is None or not older or not younger:
            self.say(self.words.t("legend.tree.flash.age_required"))
            return False
        return bool(self.editor.decide(tr.add_interval(where[0], older, younger, label=label, after=where[1])))

    def add_entry(self, cls: str | None, symbol: Mapping[str, Any], text: str | None = None) -> bool:
        """A new entry with its symbol where :meth:`_place` says."""
        where = self._place()
        if where is None:
            return False
        return bool(self.editor.decide(tr.add_entry(where[0], cls, symbol, text=text, after=where[1])))

    def cut(self, cls: str | None, text: str | None, *, on_sheet: bool) -> RectangleTool | None:
        """A new entry whose symbol is the box dragged out next on the legend picture (or the sheet)."""
        canvas = self._canvas()
        if canvas is None:
            return None
        self.say(self.words.t("legend.tree.cut.sheet_note" if on_sheet else "legend.tree.cut.picture_note"))
        self.tool = RectangleTool(canvas, lambda box: self.add_entry(cls, tr.symbol_box(box, on_sheet=on_sheet), text))
        canvas.setMapTool(self.tool)
        return self.tool

    def _dialog(self, title: str) -> tuple[QDialog, QFormLayout, QDialogButtonBox]:
        dialog = QDialog(self)
        dialog.setWindowTitle(self.words.t(title))
        form = QFormLayout(dialog)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.rejected.connect(dialog.reject)
        return dialog, form, buttons

    def _choices(self, pairs: Sequence[tuple[Any, str]]) -> QComboBox:
        combo = QComboBox()
        for value, word in pairs:
            combo.addItem(self.words.first(word, default=str(value)) if word else str(value or "—"), value)
        return combo

    def group_dialog(self) -> None:
        """+ Group: its name, kind and sign family."""
        dialog, form, buttons = self._dialog("legend.tree.dlg.group_title")
        voc = self.model.vocabulary
        label = QLineEdit()
        kind = self._choices([(g, f"legend.tree.group.{g}") for g in voc.get("group_kinds") or ()])
        family = self._choices([(None, ""), *((c, f"legend.tree.family.{c}") for c in voc.get("classes") or ())])
        form.addRow(self.words.t("legend.tree.f.label"), label)
        form.addRow(self.words.t("legend.tree.f.kind"), kind)
        form.addRow(self.words.t("legend.tree.f.family"), family)
        add = buttons.addButton(self.words.t("legend.tree.dlg.add"), QDialogButtonBox.ButtonRole.AcceptRole)
        add.clicked.connect(dialog.accept)
        form.addRow(buttons)
        if exec_dialog(dialog):
            self.add_group(label.text(), kind.currentData(), family.currentData())

    def interval_dialog(self) -> None:
        """+ Age bracket: its two ends on the scale and its label."""
        dialog, form, buttons = self._dialog("legend.tree.dlg.interval_title")
        scale = [(str(r[0]), "") for r in self.model.vocabulary.get("scale") or () if r]
        older, younger, label = self._choices(scale), self._choices(scale), QLineEdit()
        form.addRow(self.words.t("legend.tree.f.older"), older)
        form.addRow(self.words.t("legend.tree.f.younger"), younger)
        form.addRow(self.words.t("legend.tree.f.label"), label)
        add = buttons.addButton(self.words.t("legend.tree.dlg.add"), QDialogButtonBox.ButtonRole.AcceptRole)
        add.clicked.connect(dialog.accept)
        form.addRow(buttons)
        if exec_dialog(dialog):
            self.add_interval(older.currentData(), younger.currentData(), label.text() or None)

    def entry_dialog(self) -> None:
        """+ Entry: its class and caption, then its symbol: cut on the picture or the sheet, or an image file."""
        dialog, form, buttons = self._dialog("legend.tree.dlg.entry_title")
        classes = self.model.vocabulary.get("classes") or ()
        cls = self._choices([(None, "legend.cls.none"), *((c, f"legend.cls.{c}") for c in classes)])
        text = QLineEdit()
        form.addRow(self.words.t("legend.tree.f.class"), cls)
        form.addRow(self.words.t("legend.tree.dlg.caption_optional"), text)
        form.addRow(QLabel(self.words.t("legend.tree.dlg.symbol_how")))
        chosen: dict[str, str] = {}
        for how, word in (("picture", "legend.tree.btn.cut_picture"), ("sheet", "legend.tree.btn.cut_sheet"),
                          ("upload", "legend.tree.btn.upload_symbol")):  # fmt: skip
            button = buttons.addButton(self.words.t(word), QDialogButtonBox.ButtonRole.AcceptRole)
            button.clicked.connect(lambda _c=False, h=how: (chosen.update(how=h), dialog.accept()))
        form.addRow(buttons)
        if not exec_dialog(dialog):
            return
        picked, value, caption = chosen.get("how"), cls.currentData(), text.text() or None
        if picked in ("picture", "sheet"):
            self.cut(value, caption, on_sheet=picked == "sheet")
        elif picked == "upload":
            path, _ = QFileDialog.getOpenFileName(self, self.words.t("legend.tree.dlg.symbol_file"), "",
                                                  "Images (*.png *.jpg *.jpeg *.webp)")  # fmt: skip
            if path:
                self.add_entry(value, tr.symbol_upload(Path(path).read_bytes()), caption)

    # ---- the editor's state -------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        """The sync line and the buttons on while the editor takes a gesture."""
        super().refresh()
        if hasattr(self, "buttons"):
            for button in self.buttons.values():
                button.setEnabled(self.editor.editable)
            self.move_to.setEnabled(self.editor.editable)


def legend_widget(kind: str, editor: Any, words: Words, iface: Any, session: Any) -> QWidget:  # noqa: ANN401
    """The widget of a legend editor kind: Stage 2's draft with layers is its boxes', the other its entries'."""
    if kind == "legend_areas":
        return LegendAreasWidget(editor, words, iface, session)
    if kind == "legend_tree":
        return LegendTreeWidget(editor, words, iface, session)
    if getattr(editor, "parts", None):
        return LegendPairsWidget(editor, words, iface, session)
    return LegendEntriesWidget(editor, words, iface, session)
