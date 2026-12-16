# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The editable feature layers of one draft in QGIS kept in step with it (C5.4, C5.5): the working copies QGIS edits
with its own tools, each gesture a change-set, the server's history the only one.

**One draft, one or more layers.** A draft's rows may make several layers (the legend's ``pairs``: its symbols and its
descriptions): each is a working copy of its own, and all of them go through the draft's ONE queue, so a gesture on
either is one change-set of the draft, one history entry and one Undo, and a refusal puts back what it touched
whichever layer that was.

**A gesture.** QGIS's tools edit a layer's edit buffer; when an edit command ends (``editCommandEnded``; a change made
outside a command too, on ``layerModified``), the editor reads that buffer's delta (added features, new geometries,
changed attributes, deleted features), turns it into entries (``core.edits``: what the layer's declaration does not
take is put back at once with a line of why), marks each added feature with its temporary id, commits the buffer to the
working copy (``commitChanges(stopEditing=False)``: the layer stays editable, the tool active, the undo stack empty) and
queues the set (``core.sync.DraftSync``) with its before-image read from the file before the commit. The reply's rows
are then written through the data providers (``layers.workcopy.LayerCopy``): the server's truth (a clipped line, new
ids, a Wrong line turned rejected, a box squared up) replaces what was drawn.

**Undo and Redo** are the server's (C5.5, the prototype's check 11): each layer keeps one proxy command on its undo
stack when the server can undo, and one undone when it can redo, rebuilt after every reply, so QGIS's Ctrl+Z,
Ctrl+Shift+Z and toolbar buttons call ``.../undo`` and ``.../redo``. The stacks are marked clean under them (a layer
never reads "modified"), their Python objects are kept (one left to the stack alone loses its methods), and they are
disarmed before anything QGIS undoes for its own reasons (a roll-back, the end of editing).

**The journal** (``core.journal``): the sets not yet acknowledged are on disk beside the working copies, and a session
that ended with some unsent (QGIS quit, or crashed) sends them when the layers are opened again (:meth:`DraftSync.resume`).

**Locked.** While the draft is locked (a Run feeds it: the view's ``locked``, or a 409 ``run_in_progress``) the layers
are read-only and the queue waits; when the Run ends and the draft's rev moved, the rows since are read
(``changes?since=``, else the layers whole). A person who turns editing off finds it on again while the step is open.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from qgis.core import QgsFeatureRequest, QgsVectorLayer
from qgis.PyQt.QtCore import QTimer

from ..compat import QUndoCommand, is_null, suppress_form
from ..core import features as feats
from ..core.edits import Added, Gesture, NotAllowed, entries
from ..core.sync import Before, LocalCopy
from ..core.words import Words
from ..geoved_client import Client, new_key
from ..layers.styles import style_layer
from ..layers.workcopy import SID, TMP, LayerCopy, geometry_json, open_gpkg, props_of, write_gpkg
from ..log import Log
from ..net.tasks import ApiTask, TaskRegistry
from .draft import RETRY_MS, DraftEditor

__all__ = ["RETRY_MS", "LayerEditor"]


class _Proxy(QUndoCommand):
    """A command on a layer's undo stack that calls the server's Undo (its ``undo``) or Redo (its ``redo``)."""

    def __init__(self, editor: LayerEditor, text: str) -> None:
        super().__init__(text)
        self.editor = editor
        self.armed = False

    def undo(self) -> None:  # noqa: D102 - QUndoCommand's
        if self.armed:
            self.editor.undo(redo=False)

    def redo(self) -> None:  # noqa: D102 - QUndoCommand's
        if self.armed:
            self.editor.undo(redo=True)


class _Part:
    """One layer of the draft: its catalogue entry, its name in the project, its QGIS layer, working copy and file,
    and the proxies on its undo stack."""

    def __init__(self, spec: Mapping[str, Any], title: str) -> None:
        self.spec = spec
        self.name = str(spec.get("name"))
        self.title = title
        self.layer: QgsVectorLayer | None = None
        self.copy: LayerCopy | None = None
        self.path: Path | None = None
        self.proxies: list[_Proxy] = []
        self.base = 0
        self.soon = False
        self.slots: list[tuple[Any, Any]] = []


class _Copies(LocalCopy):
    """The draft's local copy over its layers' working copies (``core.sync.LocalCopy``): a reply, a before-image or a
    read of one layer goes to the copy of that layer; a gesture's temporary features are dropped from every copy."""

    def __init__(self, copies: Sequence[LayerCopy]) -> None:
        self.copies = list(copies)

    def apply(self, features: Mapping[str, Any], *, tmps: Sequence[str] = ()) -> None:
        """See :meth:`LocalCopy.apply`."""
        for copy in self.copies:
            copy.apply(features, tmps=tmps)

    def restore(self, before: Before) -> None:
        """See :meth:`LocalCopy.restore`."""
        for copy in self.copies:
            copy.restore(before)

    def replace(self, layer: str, collection: Mapping[str, Any]) -> None:
        """See :meth:`LocalCopy.replace`."""
        for copy in self.copies:
            copy.replace(layer, collection)

    def row(self, layer: str, sid: int) -> Mapping[str, Any] | None:
        """See :meth:`LocalCopy.row`."""
        return next((c.row(layer, sid) for c in self.copies if c.name == layer), None)

    def keep(self, shapes: Sequence[Mapping[str, Any]]) -> None:
        """See :meth:`LocalCopy.keep`."""
        if self.copies:
            self.copies[0].keep(shapes)


class LayerEditor(DraftEditor):
    """The editable layers of one draft of the open block (the module docstring; the sync, the lock and the history's
    buttons are ``editing.draft.DraftEditor``'s).

    Args:
        api: The signed-in client.
        tasks: Where the work runs.
        log: The log.
        words: The words of now.
        map_id: The map.
        block: The block.
        layer_spec: The (first) feature layer's catalogue entry (its ``edits`` and ``style``).
        draft_entry: Its draft's catalogue entry (its ops' schemas).
        feeding: The block's steps whose Runs feed the draft (a live job of one locks it).
        work_dir: The map's working folder.
        page: The features page size.
        title: The first layer's name in the project.
        add_layer: Puts a layer into the project (the map session's group).
        kept: Keeps shapes that could not be sent (the map session's scratch layer).
        more: The draft's other editable layers, each ``(catalogue entry, name in the project)``.
    """

    def __init__(
        self,
        *,
        api: Client,
        tasks: TaskRegistry,
        log: Log,
        words: Callable[[], Words],
        map_id: str,
        block: str,
        layer_spec: Mapping[str, Any],
        draft_entry: Mapping[str, Any] | None,
        feeding: Sequence[str],
        work_dir: Path,
        page: int,
        title: str,
        add_layer: Callable[[QgsVectorLayer], None],
        kept: Callable[[Sequence[Mapping[str, Any]]], None],
        more: Sequence[tuple[Mapping[str, Any], str]] = (),
    ) -> None:
        name = str(layer_spec.get("name"))
        draft = str(layer_spec.get("draft") or (layer_spec.get("edits") or {}).get("draft"))
        super().__init__(
            api=api, tasks=tasks, log=log, words=words, map_id=map_id, block=block, draft=draft,
            draft_entry=draft_entry, feeding=feeding, work_dir=work_dir, page=page, name=name, kept=kept,
        )  # fmt: skip
        self.parts = [_Part(layer_spec, title), *(_Part(spec, t) for spec, t in more)]
        self.spec = layer_spec
        self.title = title
        self._add_layer = add_layer
        self.layer: QgsVectorLayer | None = None
        self.copy: LayerCopy | None = None
        #: What a new feature takes when QGIS left an attribute empty (the readings' panel values).
        self.defaults: Callable[[], Mapping[str, Any]] = dict
        self._busy = False
        self._tmp_n = 0

    # ---- the parts ----------------------------------------------------------------------------------------------------

    def part(self, name: str | None = None) -> _Part:
        """The layer ``name`` of the draft (None: the first).

        Raises:
            KeyError: The draft drives no such layer.
        """
        if name is None:
            return self.parts[0]
        found = next((p for p in self.parts if p.name == name), None)
        if found is None:
            raise KeyError(f"{self.block}/{self.draft} drives no layer {name!r}")
        return found

    def layer_of(self, name: str | None = None) -> QgsVectorLayer | None:
        """The QGIS layer of the draft's layer ``name`` (None: the first), once open."""
        return self.part(name).layer

    def layers(self) -> list[Any]:
        """See :meth:`DraftEditor.layers`."""
        return [p.layer for p in self.parts if p.layer is not None]

    def paths(self) -> list[Path]:
        """See :meth:`DraftEditor.paths`."""
        return [p.path for p in self.parts if p.path is not None]

    # ---- opening and closing ----------------------------------------------------------------------------------------

    def start(self, view: Mapping[str, Any], *, done: Callable[[Any], None] | None = None) -> None:
        """Read the layers whole, write their working copies (a task), then open them in the project, editable."""
        api, map_id, block, page, draft = self.api, self.map_id, self.block, self.page, self.draft_entry
        wanted = [(p.name, p.spec, self.work_dir / block / f"{p.name}.{new_key()[:8]}.gpkg") for p in self.parts]

        def run(task: ApiTask) -> tuple[list[str], int]:
            revs: list[int] = []
            for name, spec, path in wanted:
                got = feats.read_layer(api, map_id, block, name, page=page, cancelled=task.isCanceled)
                write_gpkg(path, got, spec, draft)
                revs.append(int(got.get("rev") or 0))
            if len(set(revs)) > 1:  # the draft moved between the layers' reads: read them again
                raise InterruptedError(f"{block}/{self.draft} moved while its layers were read")
            return [str(p) for _n, _s, p in wanted], revs[0] if revs else 0

        def opened(result: Any) -> None:  # noqa: ANN401 - run's
            if self.closed:
                return
            where, rev = result
            self._open([Path(w) for w in where], rev, view)
            if done is not None:
                done(self)

        def failed(error: BaseException) -> None:
            if isinstance(error, InterruptedError) and not self.closed:
                self.start(view, done=done)
                return
            self._failed(error)

        self.tasks.start(f"field44: {block} {self.name}", run, done=opened, failed=failed)

    def _open(self, paths: Sequence[Path], rev: int, view: Mapping[str, Any]) -> None:
        copies: list[LayerCopy] = []
        for part, path in zip(self.parts, paths):
            layer = open_gpkg(path, part.title)
            style_layer(layer, part.spec.get("style"))
            suppress_form(layer)
            part.layer, part.path = layer, path
            self._add_layer(layer)
            part.copy = LayerCopy(layer, part.name, changed=self.changed.emit, kept=self._kept)
            copies.append(part.copy)

            def soon(*_args: Any, p: _Part = part) -> None:  # noqa: ANN401 - the signals' arguments
                self._soon(p)

            def disarm(p: _Part = part) -> None:
                self._disarm(p)

            part.slots = [
                (layer.editCommandEnded, soon),
                (layer.layerModified, soon),
                (layer.beforeRollBack, disarm),
                (layer.editingStopped, self._stopped),
                (layer.afterCommitChanges, self._committed),
            ]
            for signal, slot in part.slots:
                signal.connect(slot)
        first = self.parts[0]
        self.layer, self.copy, self.path = first.layer, first.copy, first.path
        self._make_sync(rev, _Copies(copies) if len(copies) > 1 else copies[0], [p.name for p in self.parts])
        self.on_view(view)
        self._edit_on()
        self._resume()
        self.changed.emit()

    def close(self) -> None:
        """Stop editing (nothing is lost: every gesture is committed locally and queued) and let the layers go."""
        self.closed = True
        self._edit_off()
        for part in self.parts:
            for signal, slot in part.slots:
                try:
                    signal.disconnect(slot)
                except (TypeError, RuntimeError):  # already gone with the layer
                    pass
            part.slots = []

    # ---- what the widgets ask ---------------------------------------------------------------------------------------

    def features(self, name: str | None = None) -> list[dict[str, Any]]:
        """The working copy's rows the server knows (as its features) of the layer ``name`` (None: the first)."""
        copy = self.part(name).copy
        return [] if copy is None else [f for f in copy.features() if isinstance(f.get("id"), int)]

    def fid(self, sid: int, name: str | None = None) -> int | None:
        """The local id of the row ``sid`` in the layer ``name`` (None: the first)."""
        copy = self.part(name).copy
        return None if copy is None else copy.index.get(int(sid))

    def select(self, sids: Sequence[int], name: str | None = None) -> None:
        """Select the rows ``sids`` on the layer ``name`` (None: the first)."""
        layer = self.part(name).layer
        if layer is not None:
            layer.selectByIds([f for f in (self.fid(s, name) for s in sids) if f is not None])

    def selected(self, name: str | None = None) -> list[int]:
        """The selected rows' server ids of the layer ``name`` (None: the first)."""
        layer = self.part(name).layer
        if layer is None:
            return []
        out = []
        for f in layer.selectedFeatures():
            sid = f.attribute(SID)
            if not is_null(sid):
                out.append(int(sid))
        return out

    # ---- editing on and off, the proxies ----------------------------------------------------------------------------

    def _lock(self, locked: bool) -> None:
        """A Run took the draft: read-only; given back: editable again."""
        if locked:
            self._edit_off()
        else:
            self._edit_on()

    def _history(self) -> None:
        self._rebuild()

    def _edit_on(self) -> None:
        if self.closed or (self.sync is not None and self.sync.locked):
            return
        self._busy = True
        try:
            for layer in self.layers():
                layer.setReadOnly(False)
                if not layer.isEditable():
                    layer.startEditing()
        finally:
            self._busy = False
        self._rebuild()

    def _edit_off(self) -> None:
        for part in self.parts:
            self._disarm(part)
        self._busy = True
        try:
            for layer in self.layers():
                if layer.isEditable():
                    layer.undoStack().clear()
                    layer.commitChanges(True)
                layer.setReadOnly(True)
        finally:
            self._busy = False

    def _disarm(self, part: _Part | None = None) -> None:
        for p in [part] if part is not None else self.parts:
            for proxy in p.proxies:
                proxy.armed = False

    def _rebuild(self) -> None:
        """Every layer's proxies (the module docstring) as the server's history stands."""
        sync = self.sync
        if sync is None or self.closed or self._busy:
            return
        for part in self.parts:
            layer = part.layer
            if layer is None or not layer.isEditable():
                continue
            if layer.isEditCommandActive() or _holds_edits(layer):
                continue  # a gesture is under way: its collection rebuilds them
            self._disarm(part)
            stack = layer.undoStack()
            self._busy = True
            try:
                stack.clear()
                kept: list[_Proxy] = []
                if sync.can_undo:
                    back = _Proxy(self, self.words().t("plugin.panel.undo", draft=self.draft))
                    stack.push(back)
                    kept.append(back)
                if sync.can_redo:
                    again = _Proxy(self, self.words().t("plugin.panel.redo", draft=self.draft))
                    stack.push(again)
                    stack.undo()
                    kept.append(again)
                stack.setClean()
                part.base = stack.index()
                for p in kept:
                    p.armed = True
                part.proxies = kept
            finally:
                self._busy = False

    def _stopped(self) -> None:
        """Editing ended: by the editor (a lock, the step closed), or by the person: on again while the step is open."""
        self._disarm()
        if not self._busy and not self.closed:
            QTimer.singleShot(0, self._edit_on)

    def _committed(self) -> None:
        """The person saved a layer (the buffer was empty: every gesture is committed already): the proxies again."""
        if not self._busy:
            QTimer.singleShot(0, self._rebuild)

    # ---- a gesture --------------------------------------------------------------------------------------------------

    def _soon(self, part: _Part) -> None:
        if self._busy or self.closed or part.soon:
            return
        part.soon = True
        QTimer.singleShot(0, lambda: self._collect(part))

    def _collect(self, part: _Part) -> None:
        """Read the layer's edit buffer's delta and send it (the module docstring)."""
        part.soon = False
        layer, sync = part.layer, self.sync
        if layer is None or sync is None or self._busy or self.closed or not layer.isEditable():
            return
        if layer.isEditCommandActive():
            return  # its end calls again
        buf = layer.editBuffer()
        if buf is None:
            return
        added, geoms = dict(buf.addedFeatures()), dict(buf.changedGeometries())
        attrs, deleted = dict(buf.changedAttributeValues()), list(buf.deletedFeatureIds())
        if not (added or geoms or attrs or deleted):
            return
        try:
            if not sync.accepting:
                raise NotAllowed("plugin.sync.locked" if sync.locked else "plugin.sync.wait")
            gesture, before, shapes, tags = self._gesture(part, added, geoms, attrs, deleted)
            changes = entries(part.spec, gesture, draft=self.draft_entry)
        except NotAllowed as no:
            self._put_back(part)
            self.said.emit(self.words().t(self.refusals.get(no.key, no.key), **no.values))
            return
        if not changes:
            self._put_back(part)
            return
        self._busy = True
        try:
            column = layer.fields().indexOf(TMP)
            for fid, tmp in tags.items():
                layer.changeAttributeValue(fid, column, tmp)
            saved = layer.commitChanges(False)
        finally:
            self._busy = False
        if not saved:
            self.log.error(f"{self.block}/{part.name}: the working copy refused the edit: {layer.commitErrors()}")
            self._put_back(part)
            return
        if part.copy is not None:
            part.copy.forget(gesture.deleted)
        self._rebuild()
        sync.submit(changes, before=before, shapes=shapes)
        self.changed.emit()

    def _gesture(
        self,
        part: _Part,
        added: Mapping[int, Any],
        geoms: Mapping[int, Any],
        attrs: Mapping[int, Mapping[int, Any]],
        deleted: Sequence[int],
    ) -> tuple[Gesture, Before, list[dict[str, Any]], dict[int, str]]:
        """The gesture, its before-image (the rows as the file holds them, before the commit), its shapes and the
        temporary ids its added features take."""
        layer = part.layer
        if layer is None:  # never an assert: the catalogue's scan blocks every assert in a plugin
            raise RuntimeError("a gesture on a part with no working copy")
        fields = layer.fields()
        known = sorted({fid for fid in [*geoms, *attrs, *deleted] if fid >= 0})
        old = {f.id(): f for f in layer.dataProvider().getFeatures(QgsFeatureRequest().setFilterFids(known))}

        def sid_of(fid: int) -> int:
            value: Any = old[fid].attribute(SID) if fid in old else None
            if value is None or is_null(value):
                raise NotAllowed("plugin.edit.saving")
            return int(value)

        defaults = dict(self.defaults())
        adds: list[Added] = []
        tags: dict[int, str] = {}
        shapes: list[dict[str, Any]] = []
        for fid, feature in added.items():
            self._tmp_n += 1
            tmp = tags[fid] = f"q{self._tmp_n}"
            props = props_of(feature)
            props.update({k: v for k, v in defaults.items() if props.get(k) is None})
            geometry = geometry_json(feature.geometry())
            if geometry is None:
                raise NotAllowed("plugin.edit.no_geometry")
            adds.append(Added(tmp, geometry, props))
            shapes.append({"type": "Feature", "id": None, "geometry": geometry, "properties": props})
        geometry_of: dict[int, dict[str, Any]] = {}
        for fid, g in geoms.items():
            if fid >= 0:
                found = geometry_json(g)
                if found is not None:
                    geometry_of[sid_of(fid)] = found
        props_of_row: dict[int, dict[str, Any]] = {}
        for fid, changes in attrs.items():
            if fid < 0:
                continue
            named: dict[str, Any] = {}
            for i, value in changes.items():
                name = fields.at(int(i)).name()
                if name in (TMP, "fid"):
                    continue
                now = None if is_null(value) else value
                was = old[fid].attribute(int(i)) if fid in old else None
                if now != (None if is_null(was) else was):
                    named[name] = now
            if named:
                props_of_row[sid_of(fid)] = named
        gone = [sid_of(fid) for fid in deleted if fid >= 0]
        touched = set(geometry_of) | set(props_of_row) | set(gone)
        copy = part.copy
        rows = {sid: (copy.row(part.name, sid) if copy is not None else None) for sid in touched}
        for sid in set(geometry_of) | set(props_of_row):
            was = rows.get(sid) or {}
            props = {**(was.get("properties") or {}), **props_of_row.get(sid, {})}
            shapes.append({"type": "Feature", "id": sid, "geometry": geometry_of.get(sid, was.get("geometry")),
                           "properties": props})  # fmt: skip
        gesture = Gesture(added=adds, geometry=geometry_of, properties=props_of_row, deleted=gone)
        return gesture, Before({part.name: rows}, list(tags.values())), shapes, tags

    def _put_back(self, part: _Part) -> None:
        """Undo what the layer's buffer holds (the gesture not sent), down to the proxies; a roll-back if anything is
        left."""
        layer = part.layer
        if layer is None:
            return
        self._disarm(part)
        self._busy = True
        try:
            stack = layer.undoStack()
            while stack.index() > part.base and stack.canUndo():
                stack.undo()
            if _holds_edits(layer):
                layer.rollBack()
                layer.startEditing()
        finally:
            self._busy = False
        self._rebuild()
        self.changed.emit()


def _holds_edits(layer: QgsVectorLayer) -> bool:
    """The edit buffer holds changes not committed to the working copy."""
    buf = layer.editBuffer()
    return buf is not None and bool(
        buf.addedFeatures() or buf.changedGeometries() or buf.changedAttributeValues() or buf.deletedFeatureIds()
    )
