# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""One open map (C4.9, C5.1 ``MapSession``): its view (the blocks' chips), its frame, the sheet in Sheet view, the
layers of the block that is open, the poll, and the generic panel's actions (Run, Stop, pick, Confirm, Undo, Redo).

**Opening** reads the map and its frame, puts the project in Sheet view (the pixel system, one map at a time: the
plugin asks before it starts a new project over other layers) and adds one layer-tree group for the map: the sheet at
its bottom, a sub-group per block above it. The sheet is streamed through a grant renewed in place every
``renew_after_s`` (a renewal refused, the grant is asked again and the layer's source swapped, its style kept), or
downloaded whole when the server or the person says so (C2.5, the prototype's decisions 4 and 5).

**A block's layers** are read when its panel is opened, never all at once (C7.4): every feature layer it declares, in
the plane, page by page at the server's size, written to the working folder and added read-only, styled by their
roles (``layers.styles``). They are read again when the block's drafts or results move (its view's revs and result
keys), and only then: a confirmation alone reads nothing. A layer a step's declared editor edits (``core.panel
.editable_layers``: the review lines, the readings) is an editor's instead (``editing.editor.LayerEditor``): its
working copy, editable while the block is open, kept in step by its own change-sets and replies. The block's result
rasters (``GET .../rasters``: ``<name>:<block>``, the probability view) are streamed beside them through grants renewed
with the sheet's, hidden at first unless the block's editor reads them (the readings').

**The pictures beside the sheet** (the frame's ``pictures``: a separate legend image) are streamed at their place in
the plane through grants renewed with the sheet's, and read again when the frame moves (an image added, replaced or
removed). An editor that reads what its draft's rows are as the block's own layer shows them (the legend's entries
and tree: :data:`READS_ITSELF`) reads them itself (:meth:`MapSession.site_layer`); the session does not read them too.

**The poll** asks the map's pulse (``GET .../pulse``: the chips, the drafts' revs, the live jobs, the frame's tag) and
reads the open block's view only when its part of the pulse moved or one of its jobs is live, and the frame again when
its tag moved: every 1.5 s while a job is live, 5 s while idle, 30 s once quiet (C7.2); a failure backs off. Every
action kicks it.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from qgis.core import (
    Qgis,
    QgsFeature,
    QgsGeometry,
    QgsLayerTreeGroup,
    QgsMapLayer,
    QgsProject,
    QgsRasterLayer,
    QgsSnappingConfig,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal

from ..core import actions, mapdata
from ..core import features as feats
from ..core.journal import waiting
from ..core.panel import LIVE, VIEWER_KINDS, editors_of
from ..core.words import Words
from ..editing.draft import DraftEditor, OpsEditor
from ..editing.editor import LayerEditor
from ..editing.viewer import RasterViewer
from ..geoved_client import ApiError, new_key
from ..layers.crs import enter_sheet_view, set_pixel
from ..layers.factory import INKS, raster_layer, swap_raster, vector_layer
from ..layers.workcopy import to_wkt
from ..log import Log
from ..net.poller import Poller
from ..net.tasks import ApiTask, TaskRegistry
from .earth import EarthView
from .server import ServerSession

__all__ = ["MapSession"]

#: The raster the sheet is read as (``GET .../rasters``: the upload, or the restored sheet once confirmed).
SHEET_VIEW = "sheet"
#: The editor kinds whose editor of ops reads its draft's rows (its layers without geometry) itself, off the block's
#: own layer (``GET .../layers/<name>``: the entries joined as the review shows them, the tree with its facts and
#: vocabulary): the session leaves those layers to it.
READS_ITSELF = frozenset({"legend_pairs", "legend_tree"})


def _block_token(view: Mapping[str, Any]) -> str:
    """What a block's layers (read at their first source: a draft's head, or a step's current result) are a function
    of: its drafts' revs and its steps' result keys. A confirmation alone changes neither, so it reads nothing again."""
    drafts = {d: (v or {}).get("rev") for d, v in (view.get("drafts") or {}).items()}
    results = [(s.get("id"), s.get("result_key")) for s in view.get("steps") or ()]
    return json.dumps([drafts, results], sort_keys=True)


def _layer_id(layer: QgsMapLayer) -> str | None:
    """The layer's id, or None once QGIS deleted it (the person removed it, or a new project cleared it: a call on
    the deleted layer raised, and the map would not close until the plugin was reloaded)."""
    try:
        return str(layer.id())
    except RuntimeError:  # the wrapped C++ object is gone
        return None


class MapSession(QObject):
    """One open map (the module docstring).

    Args:
        server: The signed-in server.
        tasks: Where the work runs.
        log: The log.
        work_dir: The working folder (this map's files go under it).
        map_id: The map.
        name: Its name.
        raster_mode: ``stream`` or ``download``.
        project: The project (QGIS's).
        words: The words of now (the person may switch the language).
        poll_floor_s: The pace of the poll while nothing goes, s (the settings').
    """

    #: The map's view changed (``view``).
    map_changed = pyqtSignal(object)
    #: A block's view changed (``block``, ``view``).
    block_changed = pyqtSignal(str, object)
    #: Something failed (the exception).
    failed = pyqtSignal(object)
    #: A word key for the panel's status line (``plugin.map.waiting_raster``), "" for none.
    status = pyqtSignal(str)
    #: A Run's settings would replace hand work (``block``, ``step``, ``settings``, the 409's extra).
    replace_needed = pyqtSignal(str, str, object, object)
    #: An editor's layer is open (``block``, the editor kind, the :class:`LayerEditor`).
    editor_ready = pyqtSignal(str, str, object)
    #: A line for the person (worded): an earlier session's unsent edits wait.
    notice = pyqtSignal(str)
    #: A block's layers were read again, or its rasters moved (``block``): the editors' widgets redraw.
    layers_changed = pyqtSignal(str)
    #: The frame was read again (a picture added or removed, the map frame confirmed, the georeferencing).
    frame_changed = pyqtSignal(object)

    def __init__(
        self,
        server: ServerSession,
        tasks: TaskRegistry,
        log: Log,
        work_dir: Path,
        map_id: str,
        name: str,
        *,
        raster_mode: str,
        project: QgsProject,
        words: Callable[[], Words],
        poll_floor_s: float = 5.0,
    ) -> None:
        super().__init__()
        self.server = server
        self.api = server.client
        self.tasks = tasks
        self.log = log
        self.map_id = map_id
        self.name = name
        self.raster_mode = raster_mode
        self.project = project
        self.words = words
        self.dir = work_dir / map_id
        self.view: Mapping[str, Any] = {}
        self.frame: Mapping[str, Any] = {}
        self.blocks: dict[str, Mapping[str, Any]] = {}
        self.open_block = ""
        self.group: QgsLayerTreeGroup | None = None
        self.sheet: QgsRasterLayer | None = None
        self._sheet_id = ""
        self._grant: dict[str, Any] | None = None
        self._renew = QTimer()
        self._renew.timeout.connect(self._renew_grant)
        self._layers: dict[tuple[str, str], tuple[str, str]] = {}  # (block, layer) -> (layer id, its file)
        self._tokens: dict[str, str] = {}  # block -> the token its layers were read at
        self._reading: set[str] = set()
        #: The open block's editors, by name (a layer's, a draft's, a viewer's step): (the editor kind, the editor).
        self.editors: dict[str, tuple[str, Any]] = {}
        #: The layers without geometry a block declares (a palette), as read: (block, layer) -> its FeatureCollection.
        self.tables: dict[tuple[str, str], Mapping[str, Any]] = {}
        #: The project's topological editing as the person had it, while the borders' editor turns it on.
        self._topology: bool | None = None
        #: The open block's result rasters: view -> {"layer": QgsRasterLayer, "grant": dict}.
        self._rasters: dict[str, dict[str, Any]] = {}
        #: The map's live jobs as the last pulse named them (``JobView``s: an agent's Run among them).
        self.jobs: list[Mapping[str, Any]] = []
        #: The pictures beside the sheet streamed now: view -> what they were read at (their digest).
        self._pictures: dict[str, str] = {}
        #: The scratch layers «Unsaved edits», by geometry type.
        self._scratch: dict[str, QgsVectorLayer] = {}
        self._marks: dict[str, str] = {}
        self._frame_tag: Any = None
        #: The person's snapping, kept while an editor's declared snapping is on.
        self._snapping: Any = None
        self.closed = False
        #: The Earth view (georeferencing's: looking only, F2).
        self.earth = EarthView(self)
        self.poller = Poller(tasks, self._poll, self._polled, self._poll_failed, idle_s=max(1.0, poll_floor_s))

    # ---- opening and closing ----------------------------------------------------------------------------------------

    def open(self, *, done: Callable[[], None] | None = None) -> None:
        """Read the map and its frame, enter Sheet view, add the group and the sheet; then poll."""

        def run(_task: ApiTask) -> tuple[Any, Any]:
            return self.api.maps_read(self.map_id), self.api.maps_frame(self.map_id)

        def opened(result: Any) -> None:  # noqa: ANN401 - run's
            if self.closed:
                return
            self.view, self.frame = result
            enter_sheet_view(self.project)
            root = self.project.layerTreeRoot()
            self.group = root.insertGroup(0, self.name)
            self.map_changed.emit(self.view)
            self._open_sheet()
            self._open_pictures()
            self.poller.start(now=False)
            unsent = waiting(self.dir)  # an earlier session's edits not sent (the journals): sent when opened
            if unsent:
                names = ", ".join(self.words().first(f"block.{b}", default=b) for b in sorted(unsent))
                self.log.info(f"{self.map_id}: unsent edits wait in the journals of {sorted(unsent)}")
                self.notice.emit(self.words().t("plugin.sync.journal", blocks=names, n=sum(unsent.values())))
            if done is not None:
                done()

        self.tasks.start(f"field44: open {self.name}", run, done=opened, failed=self.failed.emit)

    def close(self) -> None:
        """Stop polling and renewing, end the grant, take the map's layers out of the project."""
        if self.earth.active:  # Sheet view back first: the project's system and the map's group as they were
            self.earth.leave()
        self.closed = True
        self.poller.stop()
        self._renew.stop()
        self._close_editors()
        grants = [g for g in [self._grant, *(r.get("grant") for r in self._rasters.values())] if g]
        self._grant = None
        api, map_id = self.api, self.map_id
        for grant in grants:

            def end(_task: ApiTask, g: Mapping[str, Any] = grant) -> None:
                mapdata.end_grant(api, map_id, str(g["grant"]))

            self.tasks.start("field44: end grant", end, hidden=True)
        ids = [i for i, _ in self._layers.values()] + ([self._sheet_id] if self._sheet_id else [])
        ids += [i for i in (_layer_id(r["layer"]) for r in self._rasters.values()) if i is not None]
        ids += [i for i in (_layer_id(x) for x in self._scratch.values()) if i is not None]
        self._rasters.clear()
        self._scratch.clear()
        for layer_id in ids:  # by id: the project may have deleted a layer itself (a new project, a clear)
            if self.project.mapLayer(layer_id) is not None:
                self.project.removeMapLayer(layer_id)
        group = self.project.layerTreeRoot().findGroup(self.name) if self.group is not None else None
        if group is not None and group.parent() is not None:
            group.parent().removeChildNode(group)
        self.group = None
        self.sheet = None
        self._layers.clear()

    def _add(self, layer: QgsMapLayer, *, block: str = "") -> None:
        """Add ``layer`` to the project under the map's group (its block's sub-group; the sheet at the bottom)."""
        self.project.addMapLayer(layer, False)
        if self.group is None:
            return
        if not block:
            self.group.addLayer(layer)
            return
        sub = self.group.findGroup(block)
        if sub is None:
            sub = self.group.insertGroup(0, block)
        sub.insertLayer(0, layer)

    # ---- the sheet --------------------------------------------------------------------------------------------------

    def _open_sheet(self) -> None:
        self.status.emit("plugin.map.waiting_raster")
        api, map_id = self.api, self.map_id
        if self.raster_mode == "download":
            dest = self.dir / "sheet.tif"

            def fetch(task: ApiTask) -> str:
                return str(mapdata.raster_file(api, map_id, SHEET_VIEW, dest, cancelled=task.isCanceled))

            self.tasks.start("field44: download the sheet", fetch, done=self._sheet_source, failed=self._sheet_failed)
            return

        def ask(task: ApiTask) -> dict[str, Any]:
            return mapdata.grant(api, map_id, SHEET_VIEW, cancelled=task.isCanceled)

        self.tasks.start("field44: open the sheet", ask, done=self._granted, failed=self._sheet_failed)

    def _granted(self, grant: Any) -> None:  # noqa: ANN401 - a grant
        if self.closed:
            return
        self._grant = dict(grant)
        self._renew.start(int(float(grant.get("renew_after_s") or 300) * 1000))
        self._sheet_source(mapdata.vsicurl(str(grant["url"])))

    def _sheet_source(self, source: Any) -> None:  # noqa: ANN401 - a GDAL source
        if self.closed:
            return
        self.status.emit("")
        if self._sheet_id and self.project.mapLayer(self._sheet_id) is not None and self.sheet is not None:
            swap_raster(self.sheet, str(source))
            return
        name = f"{self.name} · {self.words().t('plugin.map.sheet')}"
        self.sheet = raster_layer(str(source), name)
        self._sheet_id = self.sheet.id()
        if not self.sheet.isValid():
            self.log.error(f"the sheet of {self.map_id} did not open in QGIS")
        self._add(self.sheet)

    def _sheet_failed(self, error: BaseException) -> None:
        self.status.emit("")
        self.failed.emit(error)

    def _renew_grant(self) -> None:
        self._renew_rasters()
        grant = self._grant
        if grant is None or self.closed:
            if not self._rasters:
                self._renew.stop()
            return
        api, map_id = self.api, self.map_id

        def renew(_task: ApiTask) -> dict[str, Any]:
            return mapdata.renew_grant(api, map_id, str(grant["grant"]))

        def refused(error: BaseException) -> None:
            if isinstance(error, ApiError) and error.status == 404:  # it ended: a new grant, the layer swapped
                self.log.info(f"the sheet's grant of {map_id} ended: asking a new one")
                self._grant = None
                self._open_sheet()
            else:
                self.log.warning(f"renewing the sheet's grant failed: {error}")

        self.tasks.start("field44: renew the sheet", renew, failed=refused, hidden=True)

    # ---- the blocks' views and layers -------------------------------------------------------------------------------

    def select_block(self, block: str) -> None:
        """Open ``block``'s panel: read its view now, and its layers when they moved (the module docstring)."""
        if block != self.open_block:
            self._close_editors()
        self.open_block = block
        api, map_id = self.api, self.map_id

        def run(_task: ApiTask) -> Any:  # noqa: ANN401 - a BlockView
            return api.blocks_read(map_id, block)

        self.tasks.start(f"field44: {block}", run, done=lambda v: self._block_view(block, v), failed=self.failed.emit)

    def _block_view(self, block: str, view: Mapping[str, Any]) -> None:
        if self.closed:
            return
        self.blocks[block] = view
        if block == self.open_block:
            self._open_editors(block, view)
            for _kind, editor in self.editors.values():
                editor.on_view(view)
        self.block_changed.emit(block, view)
        if block == self.open_block:
            self._maybe_read_layers(block, view)

    def _maybe_read_layers(self, block: str, view: Mapping[str, Any]) -> None:
        token = _block_token(view)
        entry = (self.server.state.blocks if self.server.state else {}).get(block) or {}
        owned = self._owned()
        layers = [f for f in entry.get("features") or () if isinstance(f, Mapping) and f.get("name") not in owned]
        results = json.dumps([(x.get("id"), x.get("result_key")) for x in view.get("steps") or ()], sort_keys=True)
        if self._marks.get(f"rasters:{block}") != results:
            self._marks[f"rasters:{block}"] = results
            self._open_rasters(block)
        if not layers or self._tokens.get(block) == token or block in self._reading:
            return
        self._reading.add(block)
        api, map_id = self.api, self.map_id
        page = self.server.state.features_page if self.server.state else 2000
        where = self.dir / block

        def run(task: ApiTask) -> list[tuple[str, str, Any]]:
            out: list[tuple[str, str, Any]] = []
            for spec in layers:
                name = str(spec["name"])
                got = feats.read_layer(api, map_id, block, name, page=page, cancelled=task.isCanceled)
                if spec.get("geometry") == "none":  # a table (a palette): kept as read, no layer in the project
                    out.append((name, "", got))
                    continue
                # a file of its own per read: a file QGIS holds open is never rewritten (Windows refuses that)
                out.append((name, str(feats.write(got, where / f"{name}.{new_key()[:8]}.geojson")), None))
            return out

        styles = {str(f.get("name")): f.get("style") for f in layers}

        def read(files: Any) -> None:  # noqa: ANN401 - run's
            self._reading.discard(block)
            if self.closed:
                return
            self._tokens[block] = token
            self._show_layers(block, files, styles)
            # A view that came while this read ran was skipped (one read at a time): read again if it moved since, or
            # its layers would stay as this read found them until the next change (a Run ending mid-read).
            latest = self.blocks.get(block)
            if latest is not None and block == self.open_block and _block_token(latest) != token:
                self._maybe_read_layers(block, latest)

        def failed(error: BaseException) -> None:
            self._reading.discard(block)
            self.failed.emit(error)

        self.tasks.start(f"field44: {block} layers", run, done=read, failed=failed)

    def _show_layers(
        self, block: str, files: list[tuple[str, str, Any]], styles: Mapping[str, Any] | None = None
    ) -> None:
        """Put the layers just read in the project in place of the old ones: the same selection (by the server's ids)
        and visibility; a table is kept in :attr:`tables`."""
        title = self.words().first(f"block.{block}", default=block)
        for i, (name, path, table) in enumerate(files):
            if table is not None:
                self.tables[(block, name)] = table
                continue
            chosen: list[int] = []
            shown = True
            old = self._layers.pop((block, name), None)
            if old is not None:
                layer_id, old_path = old
                held = self.project.mapLayer(layer_id)
                if held is not None:
                    chosen = [int(f["fid_server"]) for f in held.selectedFeatures() if f["fid_server"] is not None]
                    node = self.project.layerTreeRoot().findLayer(layer_id)
                    shown = node is None or node.itemVisibilityChecked()
                    self.project.removeMapLayer(layer_id)
                Path(old_path).unlink(missing_ok=True)
            layer = vector_layer(
                Path(path), f"{title} · {name}", ink=INKS[i % len(INKS)], style=(styles or {}).get(name)
            )
            self._layers[(block, name)] = (layer.id(), path)
            self._add(layer, block=block)
            if chosen:
                wanted = set(chosen)
                layer.selectByIds([f.id() for f in layer.getFeatures() if f["fid_server"] in wanted])
            if not shown:
                self.set_visible(layer, False)
        self.layers_changed.emit(block)

    def show_layer(self, block: str, name: str, layer: QgsMapLayer, path: Path) -> None:
        """Put a layer an editor made of what it read (the legend tree's boxes) into the block's group in place of the
        one it made before under ``name``; it leaves with the map."""
        old = self._layers.pop((block, name), None)
        if old is not None:
            if self.project.mapLayer(old[0]) is not None:
                self.project.removeMapLayer(old[0])
            Path(old[1]).unlink(missing_ok=True)
        self._layers[(block, name)] = (layer.id(), str(path))
        self._add(layer, block=block)

    def set_visible(self, layer: QgsMapLayer, on: bool) -> None:
        """Show or hide ``layer`` in the project's tree."""
        node = self.project.layerTreeRoot().findLayer(layer.id())
        if node is not None:
            node.setItemVisibilityChecked(on)

    def is_visible(self, layer: QgsMapLayer) -> bool:
        """Whether ``layer`` is shown in the project's tree."""
        node = self.project.layerTreeRoot().findLayer(layer.id())
        return node is not None and node.itemVisibilityChecked()

    def table(self, block: str, name: str) -> Mapping[str, Any]:
        """A layer without geometry of ``block`` as last read (its FeatureCollection), or an empty one."""
        return self.tables.get((block, name)) or {"features": []}

    def layer(self, block: str, name: str) -> QgsMapLayer | None:
        """The project's layer of ``block``'s feature layer ``name``, when it was read (an editor's own working copy
        too)."""
        found = self._layers.get((block, name))
        if found is not None:
            return self.project.mapLayer(found[0])
        for _kind, editor in self.editors.values():
            if isinstance(editor, LayerEditor) and editor.block == block:
                part = next((p for p in editor.parts if p.name == name), None)
                if part is not None:
                    return part.layer
        return None

    def rasters_of(self, block: str) -> dict[str, QgsRasterLayer]:
        """The block's result rasters in the project (view -> layer)."""
        return {
            v: r["layer"] for v, r in self._rasters.items() if v.endswith(f":{block}") and self._in_project(r["layer"])
        }

    def vectors_of(self, block: str) -> list[QgsMapLayer]:
        """The block's line and polygon layers in the project (its read layers and its editors' working copies)."""
        out: list[QgsMapLayer] = []
        for (b, _name), (layer_id, _path) in self._layers.items():
            layer = self.project.mapLayer(layer_id) if b == block else None
            if layer is not None:
                out.append(layer)
        out += [x for _k, e in self.editors.values() if e.block == block for x in e.layers()]
        kinds = (Qgis.GeometryType.Line, Qgis.GeometryType.Polygon)
        return [x for x in out if isinstance(x, QgsVectorLayer) and x.geometryType() in kinds]

    # ---- the poll ---------------------------------------------------------------------------------------------------

    def _poll(self, _task: ApiTask) -> tuple[Any, str, Any, str, Any]:
        block = self.open_block
        pulse = self.api.maps_pulse(self.map_id)
        mark = ""
        if block:
            jobs = [j for j in pulse.get("jobs") or () if (j or {}).get("block") == block]
            part = [(pulse.get("blocks") or {}).get(block), (pulse.get("drafts") or {}).get(block), jobs]
            mark = json.dumps(part, sort_keys=True, default=str)
        last = self.blocks.get(block) or {}
        live = any(((s or {}).get("job") or {}).get("state") in LIVE for s in last.get("steps") or ())
        read = bool(block) and (mark != self._marks.get(block) or live or not last)
        view = self.api.blocks_read(self.map_id, block) if read else None
        tag = pulse.get("frame")
        # the first poll reads the frame again too: its tag is unknown until then (a picture added meanwhile)
        frame = self.api.maps_frame(self.map_id) if tag != self._frame_tag else None
        return pulse, block, view, mark, frame

    def _polled(self, result: Any) -> bool:  # noqa: ANN401 - _poll's
        if self.closed:
            return False
        pulse, block, block_view, mark, frame = result
        self.jobs = [j for j in pulse.get("jobs") or () if isinstance(j, Mapping)]
        view = {**self.view, "blocks": pulse.get("blocks") or {}}
        changed = json.dumps(view, sort_keys=True, default=str) != json.dumps(self.view, sort_keys=True, default=str)
        self.view = view
        if changed:
            self.map_changed.emit(view)
        if frame is not None:
            self.frame = frame
            self._open_pictures()
            self.frame_changed.emit(frame)
        self._frame_tag = pulse.get("frame")
        live = bool(pulse.get("jobs"))
        if block and block_view is not None:
            self._marks[block] = mark
            before = self.blocks.get(block)
            if before != block_view:
                changed = True
                self._block_view(block, block_view)
            steps = block_view.get("steps") or ()
            live = live or any(((s or {}).get("job") or {}).get("state") in LIVE for s in steps)
        return live or changed

    def _poll_failed(self, error: BaseException) -> None:
        self.log.warning(f"polling {self.map_id}: {error}")

    def refresh(self) -> None:
        """Ask again now (after an action)."""
        self.poller.kick()

    # ---- the panel's actions ----------------------------------------------------------------------------------------

    def _act(self, what: str, fn: Callable[[], Any], *, done: Callable[[Any], None] | None = None) -> None:
        def run(_task: ApiTask) -> Any:  # noqa: ANN401 - fn's
            return fn()

        def ok(result: Any) -> None:  # noqa: ANN401 - fn's
            if done is not None:
                done(result)
            self.refresh()

        def failed(error: BaseException) -> None:
            self.failed.emit(error)
            self.refresh()

        self.tasks.start(f"field44: {what}", run, done=ok, failed=failed)

    def run(self, block: str, step: str, settings: Mapping[str, Any], *, replace: str | None = None) -> None:
        """▶ Run ``step`` with ``settings`` (``replace``: ``keep`` or ``overwrite`` after a 409 ``replace_needed``,
        which is asked of the person through :attr:`replace_needed`)."""
        api, map_id = self.api, self.map_id

        def failed(error: BaseException) -> None:
            if isinstance(error, ApiError) and error.code == "replace_needed" and replace is None:
                self.replace_needed.emit(block, step, dict(settings), dict(error.extra))
                return
            self.failed.emit(error)

        def run(_task: ApiTask) -> Any:  # noqa: ANN401 - a JobView
            return actions.run(api, map_id, block, step, settings, replace=replace)

        self.tasks.start(f"field44: run {block}", run, done=lambda _j: self.refresh(), failed=failed)
        self.refresh()

    def stop(self, job_id: str) -> None:
        """Stop a Run (the server stops at its next checkpoint); ``job_id`` its id, opaque text."""
        api, map_id = self.api, self.map_id
        self._act("stop", lambda: actions.stop(api, map_id, job_id))

    def pick(self, block: str, step: str, name: str, value: str) -> None:
        """A choice over a finished result."""
        api, map_id = self.api, self.map_id
        self._act(
            "pick",
            lambda: actions.pick(api, map_id, block, step, name, value),
            done=lambda v: self._block_view(block, v),
        )

    def confirm(self, block: str, *, settings: Mapping[str, Any] | None = None, empty: bool = False) -> None:
        """✓ Confirm ``block`` at its drafts' revs as last read, an editor's draft at the rev its working copy holds
        (with the confirm step's ``settings`` when it carries them), or as empty."""
        api, map_id, view = self.api, self.map_id, dict(self.blocks.get(block) or {})
        for _kind, editor in self.editors.values():
            if editor.block == block:
                view = editor.confirm_view(view)
        self._act(
            "confirm",
            lambda: actions.confirm(api, map_id, block, view, settings=settings, empty=empty),
            done=lambda v: self._block_view(block, v),
        )

    def undo(self, block: str, draft: str, *, redo: bool = False) -> None:
        """Undo (or redo) the last edit of ``draft`` on the server: its history is the only one (an editor's draft
        through the editor's queue, its rows written back)."""
        editor = self.editor_of(block, draft)
        if editor is not None:
            editor.undo(redo=redo)
            self.refresh()
            return
        api, map_id, view = self.api, self.map_id, dict(self.blocks.get(block) or {})
        call = actions.redo if redo else actions.undo
        self._act("redo" if redo else "undo", lambda: call(api, map_id, block, view, draft))

    def run_agent(self, block: str, step: str) -> None:
        """▶ Run a step's agent (the catalogue's ``agent``: its run route with a fresh ``request_id``)."""
        api, map_id = self.api, self.map_id
        self._act(f"run {block} {step}", lambda: api.blocks_agent_run(map_id, block, json={"request_id": new_key()}))

    def stop_agent(self, block: str, attempt_id: str) -> None:
        """Stop a step's agent: its attempt ends at its next checkpoint."""
        api, map_id = self.api, self.map_id
        self._act(f"stop {block}", lambda: api.blocks_agent_stop(map_id, block, attempt_id))

    # ---- the editors ------------------------------------------------------------------------------------------------

    def editor_of(self, block: str, draft: str) -> DraftEditor | None:
        """The open editor of ``block``'s ``draft``, if one is open."""
        return next(
            (
                e
                for _k, e in self.editors.values()
                if isinstance(e, DraftEditor) and e.block == block and e.draft == draft
            ),
            None,
        )

    def _open_editors(self, block: str, view: Mapping[str, Any]) -> None:
        """Open the editors ``block``'s steps declare that this plugin draws (``core.panel.editors_of``), once: a
        layer's (its working copy QGIS edits), a draft's ops alone, or a viewer of the step's rasters."""
        if self.editors or self.server.state is None:
            return
        entry = self.server.state.blocks.get(block) or {}
        title = self.words().first(f"block.{block}", default=block)
        for found in editors_of(entry):
            if found.kind in VIEWER_KINDS:
                viewer = RasterViewer(
                    block=block, step=found.step, kind=found.kind, rasters=functools.partial(self.rasters_of, block),
                    vectors=functools.partial(self.vectors_of, block), visible=self.set_visible,
                    is_visible=self.is_visible,
                )  # fmt: skip
                self.editors[found.name] = (found.kind, viewer)
                viewer.on_view(view)
                self.editor_ready.emit(block, found.kind, viewer)
                continue
            editor: DraftEditor
            if found.layer is not None:
                specs = list(found.layers) or [found.layer]
                for spec in specs:  # the read-only copies the session read before give way to the working copies
                    old = self._layers.pop((block, str(spec.get("name"))), None)
                    if old is not None and self.project.mapLayer(old[0]) is not None:
                        self.project.removeMapLayer(old[0])
                name = str(found.layer.get("name"))
                editor = LayerEditor(
                    api=self.api,
                    tasks=self.tasks,
                    log=self.log,
                    words=self.words,
                    map_id=self.map_id,
                    block=block,
                    layer_spec=found.layer,
                    draft_entry=found.draft,
                    feeding=found.feeding,
                    work_dir=self.dir,
                    page=self.server.state.features_page,
                    title=f"{title} · {name}",
                    add_layer=functools.partial(self._add, block=block),
                    kept=self._keep,
                    more=[(spec, f"{title} · {spec.get('name')}") for spec in specs[1:]],
                )
            else:
                editor = OpsEditor(
                    api=self.api, tasks=self.tasks, log=self.log, words=self.words, map_id=self.map_id, block=block,
                    draft=found.draft_id, draft_entry=found.draft, feeding=found.feeding, work_dir=self.dir,
                    page=self.server.state.features_page, name=found.name, kept=self._keep,
                )  # fmt: skip
            editor.replied.connect(self.refresh)
            self.editors[found.name] = (found.kind, editor)
            if found.kind in READS_ITSELF:  # the block's layers it reads itself are not the session's any more
                for name in self._owned():
                    gone = self._layers.pop((block, name), None)
                    self.tables.pop((block, name), None)
                    if gone is not None and self.project.mapLayer(gone[0]) is not None:
                        self.project.removeMapLayer(gone[0])
            editor.start(view, done=functools.partial(self._editor_opened, block, found.kind))
            snap = ((found.draft or {}).get("rules") or {}).get("snap")
            if isinstance(snap, Mapping) and snap.get("unit") == "screen_px":
                self._snap(float(snap.get("vertex") or 10))
            if found.kind == "partition" and self._topology is None:  # a junction moves on every border there
                self._topology = bool(self.project.topologicalEditing())
                self.project.setTopologicalEditing(True)

    def _editor_opened(self, block: str, kind: str, editor: Any) -> None:  # noqa: ANN401 - an editor
        if not self.closed and editor in (e for _k, e in self.editors.values()):
            self.editor_ready.emit(block, kind, editor)

    def _snap(self, pixels: float) -> None:
        """The declared snapping while the editor is open (C4.5: to vertices and lines, ``pixels`` screen px, the
        active layer), the person's own kept to restore."""
        config = self.project.snappingConfig()
        if self._snapping is None:
            self._snapping = QgsSnappingConfig(config)
        config.setEnabled(True)
        config.setMode(Qgis.SnappingMode.ActiveLayer)
        config.setTypeFlag(Qgis.SnappingType.Vertex | Qgis.SnappingType.Segment)
        config.setTolerance(pixels)
        config.setUnits(Qgis.MapToolUnit.Pixels)
        self.project.setSnappingConfig(config)

    def _close_editors(self) -> None:
        if self._snapping is not None:
            self.project.setSnappingConfig(self._snapping)
            self._snapping = None
        if self._topology is not None:
            self.project.setTopologicalEditing(self._topology)
            self._topology = None
        editors, self.editors = list(self.editors.values()), {}
        for _kind, editor in editors:
            editor.close()
            for layer in editor.layers():
                if layer is not None and self.project.mapLayer(layer.id()) is not None:
                    self.project.removeMapLayer(layer.id())
            for path in editor.paths():
                try:
                    path.unlink()
                except OSError:  # still held (Windows): the next session's clean-up takes it
                    pass

    def _owned(self) -> set[str]:
        """The feature layers the open editors hold or read themselves (the session reads none of them)."""
        entry = (self.server.state.blocks if self.server.state else {}).get(self.open_block) or {}
        out: set[str] = set(self.editors)
        for kind, editor in self.editors.values():
            if isinstance(editor, LayerEditor):
                out.update(p.name for p in editor.parts)
            elif kind in READS_ITSELF and isinstance(editor, DraftEditor):
                out.update(
                    str(f.get("name"))
                    for f in entry.get("features") or ()
                    if isinstance(f, Mapping) and f.get("draft") == editor.draft and f.get("geometry") == "none"
                )
        return out

    # ---- what an editor reads itself ------------------------------------------------------------------------------------

    def site_layer(
        self,
        block: str,
        name: str,
        done: Callable[[Any], None],
        failed: Callable[[BaseException], None] | None = None,
    ) -> None:
        """Read ``block``'s own layer ``name`` (``GET .../layers/<name>``: what the site's page reads) in a task; its
        payload to ``done`` (on the main thread, while the map is open)."""
        api, map_id = self.api, self.map_id

        def run(_task: ApiTask) -> Any:  # noqa: ANN401 - a layer's payload
            return api.blocks_layer(map_id, block, name)

        def read(payload: Any) -> None:  # noqa: ANN401 - run's
            if not self.closed:
                done(payload)

        def refused(error: BaseException) -> None:
            if self.closed:
                return
            if failed is not None:
                failed(error)
            else:
                self.failed.emit(error)

        self.tasks.start(f"field44: {block} {name}", run, done=read, failed=refused, hidden=True)

    def job(self, job_id: str, done: Callable[[Any], None]) -> None:
        """Read the job ``job_id`` (opaque text) of the map (a ``JobView``) in a task; to ``done`` on the main thread."""
        api, map_id = self.api, self.map_id

        def run(_task: ApiTask) -> Any:  # noqa: ANN401 - a JobView
            return api.jobs_read(map_id, str(job_id))

        def read(found: Any) -> None:  # noqa: ANN401 - run's
            if not self.closed:
                done(found)

        def failed(error: BaseException) -> None:
            self.log.warning(f"reading job {job_id}: {error}")

        self.tasks.start("field44: a job", run, done=read, failed=failed, hidden=True)

    def act(self, what: str, fn: Callable[[], Any], *, done: Callable[[Any], None] | None = None) -> None:
        """Call the server off the main thread (``fn``), then read the map again; a failure is said."""
        self._act(what, fn, done=done)

    # ---- the pictures beside the sheet ------------------------------------------------------------------------------

    def _open_pictures(self) -> None:
        """Stream every picture the frame places beside the sheet (the module docstring); one gone is taken out."""
        pictures = {
            str(p.get("id")): p
            for p in (self.frame or {}).get("pictures") or ()
            if isinstance(p, Mapping) and p.get("id") not in (None, SHEET_VIEW)
        }
        for view in [v for v in self._pictures if v not in pictures]:
            held = self._rasters.pop(view, None)
            self._pictures.pop(view, None)
            if held is not None and self._in_project(held["layer"]):
                self.project.removeMapLayer(held["layer"].id())
        api, map_id = self.api, self.map_id
        for view, picture in pictures.items():
            mark = str(picture.get("sha256") or picture.get("width_px"))
            if self._pictures.get(view) == mark:
                continue
            self._pictures[view] = mark

            def ask(task: ApiTask, v: str = view) -> dict[str, Any]:
                return mapdata.grant(api, map_id, v, cancelled=task.isCanceled)

            def granted(grant: Any, v: str = view) -> None:  # noqa: ANN401 - a grant
                if not self.closed:
                    self._picture(v, grant)

            def failed(error: BaseException, v: str = view) -> None:
                self._pictures.pop(v, None)
                self.log.warning(f"the picture {v} of {map_id}: {error}")

            self.tasks.start(f"field44: the picture {view}", ask, done=granted, failed=failed, hidden=True)

    def _picture(self, view: str, grant: Mapping[str, Any]) -> None:
        source = mapdata.vsicurl(str(grant["url"]))
        held = self._rasters.get(view)
        if held is not None and self._in_project(held["layer"]):
            swap_raster(held["layer"], source)
            held["grant"] = dict(grant)
            return
        name = f"{self.name} · {self.words().first(f'block.{view}', default=view)}"
        layer = raster_layer(source, name)
        self._rasters[view] = {"layer": layer, "grant": dict(grant)}
        self._add(layer)
        if not self._renew.isActive():
            self._renew.start(int(float(grant.get("renew_after_s") or 300) * 1000))

    def picture(self, view: str) -> QgsRasterLayer | None:
        """The project's layer of the picture ``view`` beside the sheet (the legend image), once streamed."""
        held = self._rasters.get(view)
        return held["layer"] if held is not None and self._in_project(held["layer"]) else None

    def _in_project(self, layer: QgsMapLayer) -> bool:
        """Whether ``layer`` is alive and still in the project."""
        layer_id = _layer_id(layer)
        return layer_id is not None and self.project.mapLayer(layer_id) is not None

    def _keep(self, shapes: Any) -> None:  # noqa: ANN401 - a sequence of GeoJSON features
        """Put shapes the sync could not send into «Unsaved edits» (C5.4: nothing drawn is lost silently)."""
        for shape in shapes:
            kind = str((shape.get("geometry") or {}).get("type") or "")
            if not kind:
                continue
            layer = self._scratch.get(kind)
            if layer is None or not self._in_project(layer):  # the person removed it: a new one keeps the shapes
                layer = QgsVectorLayer(kind, self.words().t("plugin.sync.scratch"), "memory")
                set_pixel(layer)
                self._scratch[kind] = layer
                self._add(layer)
            f = QgsFeature(layer.fields())
            f.setGeometry(QgsGeometry.fromWkt(to_wkt(shape["geometry"])))
            layer.dataProvider().addFeatures([f])
            layer.triggerRepaint()

    # ---- the block's result rasters ---------------------------------------------------------------------------------

    def _open_rasters(self, block: str) -> None:
        """Stream ``block``'s result rasters (the module docstring), each through a grant of its own."""
        api, map_id = self.api, self.map_id
        shown = any(kind == "readings" for kind, _e in self.editors.values())  # the readings' editor reads them

        def run(task: ApiTask) -> list[tuple[str, dict[str, Any]]]:
            listed = api.rasters_list(map_id).get("rasters") or ()
            views = [str(r.get("view")) for r in listed if str(r.get("view", "")).endswith(f":{block}")]
            return [(v, mapdata.grant(api, map_id, v, cancelled=task.isCanceled)) for v in views]

        def granted(found: Any) -> None:  # noqa: ANN401 - run's
            if self.closed or block != self.open_block:
                return
            for view, grant in found:
                self._raster(block, view, grant, visible=shown)
            for _kind, editor in self.editors.values():
                if isinstance(editor, RasterViewer) and editor.block == block:
                    editor.rasters_moved()
            self.layers_changed.emit(block)

        def failed(error: BaseException) -> None:
            self.log.warning(f"the rasters of {block}: {error}")

        self.tasks.start(f"field44: {block} rasters", run, done=granted, failed=failed, hidden=True)

    def _raster(self, block: str, view: str, grant: Mapping[str, Any], *, visible: bool) -> None:
        source = mapdata.vsicurl(str(grant["url"]))
        held = self._rasters.get(view)
        if held is not None and self._in_project(held["layer"]):
            swap_raster(held["layer"], source)
            held["grant"] = dict(grant)
            return
        title = self.words().first(f"block.{block}", default=block)
        layer = raster_layer(source, f"{title} · {view.split(':', 1)[0]}")
        self._rasters[view] = {"layer": layer, "grant": dict(grant)}
        self._add(layer, block=block)
        node = self.project.layerTreeRoot().findLayer(layer.id())
        if node is not None:
            node.setItemVisibilityChecked(visible)
        if not self._renew.isActive():
            self._renew.start(int(float(grant.get("renew_after_s") or 300) * 1000))

    def _renew_rasters(self) -> None:
        api, map_id = self.api, self.map_id
        for view, held in list(self._rasters.items()):
            grant = held.get("grant") or {}
            if not self._in_project(held["layer"]):  # the person removed it: its grant ends, nothing brings it back
                self._rasters.pop(view, None)
                if grant.get("grant"):

                    def end(_task: ApiTask, g: Any = grant) -> None:  # noqa: ANN401 - a grant
                        mapdata.end_grant(api, map_id, str(g["grant"]))

                    self.tasks.start("field44: end grant", end, hidden=True)
                continue

            def renew(_task: ApiTask, g: Any = grant) -> Any:  # noqa: ANN401 - a grant
                return mapdata.renew_grant(api, map_id, str(g["grant"]))

            def refused(error: BaseException, v: str = view) -> None:
                if isinstance(error, ApiError) and error.status == 404 and v in self._rasters:
                    self.tasks.start(
                        "field44: a raster's grant",
                        lambda t: mapdata.grant(api, map_id, v, cancelled=t.isCanceled),
                        done=lambda g: None if self.closed else self._raster(self.open_block, v, g, visible=True),
                        hidden=True,
                    )

            self.tasks.start("field44: renew a raster", renew, failed=refused, hidden=True)
