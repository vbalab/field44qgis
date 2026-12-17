# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The plugin inside QGIS (C6.1 tier 3; P5.1's, P5.2's and P5.3's tests): every module imports on this QGIS and Qt, the
pixel system and the layers, the key in QGIS's authentication database and the transport over QGIS's network stack,
and the dock driven as a person would: sign in, the list, a map opened (the sheet streamed, its grant renewed and
replaced), Restore and the map frame from Run to Confirm through the generic panel, a Run stopped, the download added
to the project, a sheet uploaded, the words in Russian, a plugin too old, another program's key, the sheet downloaded
whole; then the faults and the strike readings edited with QGIS's own edits, from the first Run to ✓ Confirm; then
Restore's gate and viewer, the map frame's areas, the polygons from their levels to confirmed classes, and check 14 on
the plugin's own path (a dense sheet's working copy)."""

from __future__ import annotations

import importlib
import json
import os
import pkgutil
import time
from pathlib import Path
from typing import Any

import pytest

from conftest import wait_until  # the suite's own conftest (no package: as QGIS's own suites)

WAIT = 120.0
#: The docks a test made: each is shut down after it (its map closed, its tasks' outcomes dropped and drained).
_DOCKS: list[Any] = []


@pytest.fixture(autouse=True)
def _shut_docks(qgis_app: Any, project: Any) -> Any:  # noqa: ANN401 - torn down before the project is cleared
    yield
    while _DOCKS:
        dock = _DOCKS.pop()
        dock.shutdown()
        wait_until(lambda d=dock: d.tasks.running == 0, WAIT, "the dock's tasks to end")


def _new_dock(project: Any, settings: Any = None) -> Any:  # noqa: ANN401
    from field44.log import Log
    from field44.net.tasks import TaskRegistry
    from field44.settings import Settings
    from field44.ui.dock import Field44Dock

    dock = Field44Dock(None, settings or Settings(), Log(), TaskRegistry(), project)
    _DOCKS.append(dock)
    return dock


def _dock(server: dict[str, Any], project: Any, *, lang: str = "en", raster_mode: str = "auto") -> Any:  # noqa: ANN401
    """A dock signed in with the server's QGIS key (stored in QGIS's database first), its list read."""
    from field44.auth.keys import KeyStore
    from field44.settings import Settings

    settings = Settings()
    settings.language = lang
    settings.raster_mode = raster_mode
    dock = _new_dock(project, settings)
    dock.sign_in(server["base_url"], KeyStore().store(server["base_url"], server["key"]))
    wait_until(lambda: dock.server is not None and dock.library.rows, WAIT, "signed in and the list read")
    return dock


def _panel(dock: Any, block: str) -> Any:  # noqa: ANN401
    dock.select_block(block)
    return wait_until(lambda: dock.panel is not None and dock.panel.model.id == block and dock.panel, WAIT, block)


def _open(dock: Any, map_id: str) -> Any:  # noqa: ANN401
    name = next((r.name for r in dock.library.rows if r.map_id == map_id), map_id)
    dock.open_map(map_id, name)
    return wait_until(lambda: dock.map is not None and dock.map.sheet is not None and dock.map.sheet, WAIT, "the sheet")


def _restore_off(dock: Any) -> None:  # noqa: ANN401
    """Confirm Restore with its switch off, through the panel (its Confirm carries the step's settings)."""
    panel = _panel(dock, "restore")
    if panel.model.chip == "confirmed":
        return
    for card in panel.cards.values():
        for control in card.controls:
            if control.setting.kind == "bool":
                control.widget.setChecked(False)
    panel.confirm_button.click()
    wait_until(lambda: dock.panel is not None and dock.panel.model.chip == "confirmed", WAIT, "restore confirmed",
               lambda: dock.error.text())  # fmt: skip


def _run_first(dock: Any, block: str) -> Any:  # noqa: ANN401
    panel = _panel(dock, block)
    card = next(c for c in panel.cards.values() if c.run_button.isVisibleTo(panel) and c.run_button.isEnabled())
    card.run_button.click()
    return card.model.id


def test_every_module_imports_and_the_pixel_system_holds_the_layers(
    qgis_app: Any, project: Any, tmp_path: Path
) -> None:  # noqa: ANN401
    import field44
    from field44.core import features
    from field44.layers.crs import PIXEL_NAME, enter_sheet_view, pixel_crs
    from field44.layers.factory import raster_layer, vector_layer
    from osgeo import gdal

    for info in pkgutil.walk_packages(field44.__path__, "field44."):
        importlib.import_module(info.name)
    from field44.core.panel import EDITOR_KINDS
    from field44.ui.editors import DRAWN

    assert DRAWN == set(EDITOR_KINDS), "the editor kinds the panel treats as the plugin's are the ones it draws"
    assert pixel_crs().isValid() and PIXEL_NAME in pixel_crs().toWkt()
    enter_sheet_view(project)
    assert project.crs() == pixel_crs() and project.ellipsoid() == "NONE"
    tif = tmp_path / "s.tif"
    ds = gdal.GetDriverByName("GTiff").Create(str(tif), 40, 30, 3, gdal.GDT_Byte)
    ds.SetGeoTransform((0, 1, 0, 0, 0, -1))
    ds = None
    sheet = raster_layer(str(tif), "s")
    assert sheet.isValid() and sheet.crs() == pixel_crs()
    box = sheet.extent()
    assert (box.xMinimum(), box.xMaximum(), box.yMinimum(), box.yMaximum()) == (0, 40, -30, 0)
    ring = [[0.0, 0.0], [10.0, 0.0], [10.0, -5.0], [0.0, -5.0], [0.0, 0.0]]
    path = features.write(
        {"features": [{"id": 7, "geometry": {"type": "Polygon", "coordinates": [ring]}, "properties": {"top": [1]}}]},
        tmp_path / "a.geojson",
    )
    layer = vector_layer(path, "a")
    assert layer.isValid() and layer.crs() == pixel_crs() and layer.readOnly() and layer.featureCount() == 1
    feature = next(layer.getFeatures())
    assert feature["fid_server"] == 7 and feature.geometry().boundingBox().yMinimum() == -5.0


class FakeIface:
    """What the plugin asks of QGIS's interface, over a real main window (the desktop app's own is not started)."""

    def __init__(self) -> None:
        from qgis.gui import QgsMessageBar
        from qgis.PyQt.QtWidgets import QMainWindow

        self.window = QMainWindow()
        self.bar = QgsMessageBar()
        self.menus: list[Any] = []
        self.icons: list[Any] = []
        self.docks: list[Any] = []

    def mainWindow(self) -> Any:  # noqa: ANN401, N802 - QGIS's names
        return self.window

    def messageBar(self) -> Any:  # noqa: ANN401, N802
        return self.bar

    def addPluginToMenu(self, name: str, action: Any) -> None:  # noqa: ANN401, N802
        self.menus.append((name, action))

    def removePluginMenu(self, name: str, action: Any) -> None:  # noqa: ANN401, N802
        self.menus.remove((name, action))

    def addToolBarIcon(self, action: Any) -> None:  # noqa: ANN401, N802
        self.icons.append(action)

    def removeToolBarIcon(self, action: Any) -> None:  # noqa: ANN401, N802
        self.icons.remove(action)

    def addDockWidget(self, area: Any, dock: Any) -> None:  # noqa: ANN401, N802
        self.window.addDockWidget(area, dock)
        self.docks.append(dock)

    def removeDockWidget(self, dock: Any) -> None:  # noqa: ANN401, N802
        self.window.removeDockWidget(dock)
        self.docks.remove(dock)

    def newProject(self, prompt: bool = True) -> bool:  # noqa: N802
        from qgis.core import QgsProject

        QgsProject.instance().clear()
        return True


def test_qgis_reads_the_metadata_and_starts_and_unloads_the_plugin(qgis_app: Any, project: Any) -> None:  # noqa: ANN401
    import qgis.utils
    from qgis.core import Qgis

    from conftest import ROOT

    found = dict(qgis.utils.findPlugins(str(ROOT)))
    meta = found["field44"]
    assert meta.get("general", "name") == "field44" and meta.get("general", "qgisMinimumVersion") == "3.40"
    try:
        from pyplugin_installer.version_compare import isCompatible
    except ImportError:  # pragma: no cover - a build without the plugin installer
        isCompatible = None  # noqa: N806
    if isCompatible is not None:
        assert isCompatible(Qgis.version(), meta.get("general", "qgisMinimumVersion"),
                            meta.get("general", "qgisMaximumVersion"))  # fmt: skip
    fake = FakeIface()
    qgis.utils.iface = fake
    try:
        assert qgis.utils.loadPlugin("field44") and qgis.utils.startPlugin("field44")
        assert len(fake.menus) == 1 and len(fake.icons) == 1 and len(fake.docks) == 1
        assert fake.docks[0].objectName() == "field44Dock" and fake.menus[0][1].objectName() == "field44Show"
        assert qgis.utils.unloadPlugin("field44")
        assert not fake.menus and not fake.icons and not fake.docks
    finally:
        qgis.utils.iface = None


def test_the_key_lives_in_qgis_and_the_transport_is_qgiss(
    qgis_app: Any,  # noqa: ANN401
    server: dict[str, Any],
) -> None:
    from field44.auth.keys import KeyStore
    from field44.core.session import new_client
    from field44.core.version import PLUGIN_VERSION
    from field44.geoved_client import ApiError, TransportError
    from field44.net.adapter import QgisTransport
    from field44.net.tasks import TaskRegistry
    from qgis.core import QgsSettings

    keys = KeyStore()
    cfg = keys.store(server["base_url"], server["key"])
    assert keys.exists(cfg)
    settings = QgsSettings()
    assert not any("gvk_" in str(settings.value(k)) for k in settings.allKeys()), "the key is in no setting"
    api = new_client(server["base_url"], transport=QgisTransport(cfg), client=f"qgis/{PLUGIN_VERSION}")
    tasks = TaskRegistry()
    got: dict[str, Any] = {}
    tasks.start("caps", lambda _t: api.meta_capabilities(), done=lambda v: got.update(caps=v))
    wait_until(lambda: "caps" in got, WAIT, "capabilities in a task")
    assert got["caps"]["api"] == "1"
    with pytest.raises(ApiError) as missing:  # a 404's body is read: the API's own code
        api.maps_read("0" * 16)
    assert (missing.value.status, missing.value.code) == (404, "unknown_map")
    assert api.me_read()["key"]["client"] == "qgis"
    keys.remove(cfg)
    assert not keys.exists(cfg)
    with pytest.raises(TransportError, match="authentication config"):  # gone: QGIS sends nothing at all
        api.meta_capabilities()


def test_a_map_from_sign_in_to_its_download_through_the_dock(
    qgis_app: Any,
    server: dict[str, Any],
    project: Any,  # noqa: ANN401
) -> None:
    from field44.core import mapdata
    from field44.layers.crs import pixel_crs

    dock = _dock(server, project)
    assert server["map_id"] in {r.map_id for r in dock.maps.rows()}
    sheet = _open(dock, server["map_id"])
    assert sheet.isValid() and sheet.crs() == pixel_crs() and project.crs() == pixel_crs()
    assert "/vsicurl?empty_dir=yes&use_head=no&url=" in sheet.source()
    box = sheet.extent()
    assert box.xMinimum() == 0 and box.yMaximum() == 0 and box.width() > 0 and box.height() > 0
    assert project.layerTreeRoot().findGroup(dock.map.name) is not None

    # the grant renewed in place, then ended on the server: the layer's source swapped to a new grant, still valid
    before = sheet.source()
    old = dict(dock.map._grant)
    dock.map._renew_grant()
    mapdata.end_grant(dock.server.client, server["map_id"], old["grant"])
    dock.map._renew_grant()
    wait_until(lambda: dock.map._grant is not None and dock.map._grant["grant"] != old["grant"], WAIT, "a new grant")
    wait_until(lambda: dock.map.sheet.source() != before, WAIT, "the source swapped")
    assert dock.map.sheet.isValid() and dock.map.sheet.crs() == pixel_crs()

    _restore_off(dock)
    step = _run_first(dock, "frame")
    wait_until(
        lambda: any(s.id == step and s.job is not None and s.job.state == "done" for s in dock.panel.model.steps),
        WAIT,
        "the map frame's Run",
    )

    def outline_read() -> Any:  # noqa: ANN401 - the layer once read again after the Run (its draft moved)
        layer = dock.map.layer("frame", "mask_outline")
        return layer if layer is not None and layer.featureCount() >= 1 else None

    outline = wait_until(outline_read, WAIT, "the frame's outline read again after the Run")
    assert outline.isValid() and outline.crs() == pixel_crs() and outline.readOnly()
    panel = dock.panel
    assert panel.confirm_button.isEnabled() and "[" not in panel.confirm_button.text()
    outline_id = outline.id()
    panel.confirm_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "the map frame confirmed",
               lambda: f"{dock.panel.model.chip}; {dock.error.text()}")  # fmt: skip

    assert dock.map.layer("frame", "mask_outline").id() == outline_id, "a confirmation alone reads no layer again"
    dialog = dock.download()
    assert dialog is not None
    dialog._add()
    wait_until(lambda: dialog.added, WAIT * 2, "the download's GeoPackage added")
    added = [project.mapLayer(i) for i in dialog.added]
    assert added and all(layer.isValid() and layer.crs() == pixel_crs() for layer in added)
    name, ids = dock.map.name, [dock.map.layer("frame", "mask_outline").id(), dock.map.sheet.id()]
    dock.close_map()  # the map's layers leave the project (and QGIS deletes them)
    assert dock.map is None and project.layerTreeRoot().findGroup(name) is None
    assert all(project.mapLayer(i) is None for i in ids)


def test_a_run_is_stopped_from_the_panel(qgis_app: Any, server: dict[str, Any], project: Any) -> None:  # noqa: ANN401
    slow = Path(server["slow"])
    dock = _dock(server, project)
    _open(dock, server["map_id2"])
    _restore_off(dock)
    slow.write_text("hold", encoding="utf-8")
    try:
        step = _run_first(dock, "frame")
        card = wait_until(
            lambda: dock.panel.cards[step].stop_button.isVisibleTo(dock.panel) and dock.panel.cards[step],
            WAIT,
            "the Run live",
        )
        assert not card.run_button.isEnabled() and not dock.panel.confirm_button.isEnabled()
        card.stop_button.click()
        # the Stop is sent from a task: the model is let go only once the server has it (else the Run may end first)
        wait_until(lambda: not any(t.description() == "field44: stop" for t in dock.tasks._live), WAIT, "the Stop sent")
    finally:
        slow.unlink()
    wait_until(
        lambda: any(
            s.id == step and s.job is not None and s.job.error_code == "run_stopped" for s in dock.panel.model.steps
        ),
        WAIT,
        "the Run stopped",
        lambda: f"{[(s.id, s.job) for s in dock.panel.model.steps]}; {dock.error.text()}",
    )
    dock.close_map()


def test_a_sheet_is_uploaded_and_the_dock_speaks_russian(
    qgis_app: Any,
    server: dict[str, Any],
    project: Any,
    tmp_path: Path,  # noqa: ANN401
) -> None:
    from field44.core.words import Words
    from qgis.PyQt.QtGui import QColor, QImage

    image = QImage(256, 192, QImage.Format.Format_RGB32)
    image.fill(QColor(200, 180, 150))
    stamp = time.time_ns()  # bytes of its own: the same server serves every QGIS version's run (no duplicate)
    for i in range(8):
        image.setPixelColor(i, 0, QColor((stamp >> (8 * i)) & 255, 0, 0))
    for x in range(20, 180):
        image.setPixelColor(x, 100, QColor(0, 0, 0))
    path = tmp_path / "uploaded sheet.png"
    assert image.save(str(path))
    dock = _dock(server, project, lang="ru")
    assert dock.tabs.tabText(0) == "Карты"
    before = {r.map_id for r in dock.library.rows}
    dock.upload_sheet(str(path), None, ask=False)
    wait_until(lambda: dock.map is not None and dock.map.map_id not in before, WAIT, "the uploaded sheet opened")
    wait_until(lambda: dock.map.map_id in {r.map_id for r in dock.library.rows}, WAIT, "the list read again")
    panel = _panel(dock, "frame")
    english = Words("en", dock.server.state.words)
    assert panel.model.title == dock.words().t("block.frame") != english.t("block.frame")
    assert all("[" not in c.title() for c in panel.cards.values())
    dock.close_map()


def test_too_old_a_plugin_and_another_programs_key_are_said_and_nothing_else_runs(
    qgis_app: Any,
    server: dict[str, Any],
    project: Any,
    monkeypatch: pytest.MonkeyPatch,  # noqa: ANN401
) -> None:
    import field44.core.version as version
    from field44.auth.keys import KeyStore
    from field44.settings import Settings

    monkeypatch.setattr(version, "PLUGIN_VERSION", "0.0.1")
    settings = Settings()
    settings.language = "en"
    dock = _new_dock(project, settings)
    dock.sign_in(server["base_url"], KeyStore().store(server["base_url"], server["key"]))
    wait_until(lambda: dock.card.isVisibleTo(dock), WAIT, "the update card")
    assert "0.0.1" in dock.card.text() and not dock.tabs.isEnabled() and not dock.library.rows
    monkeypatch.undo()
    other = _new_dock(project, settings)
    keys = KeyStore()
    cfg = keys.store(server["base_url"], server["python_key"])
    other.sign_in(server["base_url"], cfg)
    wait_until(lambda: other.error.isVisibleTo(other), WAIT, "the refusal")
    assert "python" in other.error.text() and other.server is None
    assert not keys.exists(cfg), "a key the plugin cannot use is not kept"


def test_the_sheet_downloaded_whole_when_asked(
    qgis_app: Any,  # noqa: ANN401
    server: dict[str, Any],
    project: Any,  # noqa: ANN401
) -> None:
    from field44.layers.crs import pixel_crs

    dock = _dock(server, project, raster_mode="download")
    sheet = _open(dock, server["map_id"])
    assert sheet.isValid() and sheet.crs() == pixel_crs() and not sheet.source().startswith("/vsicurl")
    assert Path(sheet.source()).is_file()
    diagnostics = dock.diagnostics()
    assert "gvk_" not in diagnostics and json.loads(diagnostics.split("\n\n", 1)[0])["plugin"]
    dock.close_map()


# ---- P5.2: lines and points -------------------------------------------------------------------------------------------


def _fresh_map(dock: Any, tmp_path: Path, name: str) -> str:  # noqa: ANN401
    """A sheet of its own uploaded, opened, Restore confirmed off and the map frame Run and confirmed (the panel's)."""
    from qgis.PyQt.QtGui import QColor, QImage

    image = QImage(256, 192, QImage.Format.Format_RGB32)
    image.fill(QColor(205, 185, 150))
    stamp = time.time_ns()
    for i in range(8):
        image.setPixelColor(i, 1, QColor((stamp >> (8 * i)) & 255, 3, 0))
    for x in range(30, 220):
        image.setPixelColor(x, 96, QColor(20, 20, 20))
    path = tmp_path / f"{name}.png"
    assert image.save(str(path))
    made = dock.server.client.upload(str(path))
    map_id = str(made["map"]["map_id"])
    dock.load_library(more=False)
    wait_until(lambda: map_id in {r.map_id for r in dock.library.rows}, WAIT, "the sheet listed")
    _open(dock, map_id)
    _restore_off(dock)
    step = _run_first(dock, "frame")
    wait_until(lambda: any(s.id == step and s.job is not None and s.job.state == "done" for s in dock.panel.model.steps),
               WAIT, "the map frame's Run")  # fmt: skip
    dock.panel.confirm_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "the frame confirmed", lambda: dock.error.text())
    return map_id


def _editor(dock: Any, block: str, layer: str) -> Any:  # noqa: ANN401 - the editor's widget
    _panel(dock, block)
    widget = wait_until(lambda: dock.editor_widgets.get(layer), WAIT, f"the {block} editor", lambda: dock.error.text())
    wait_until(lambda: widget.editor.layer is not None and widget.editor.layer.isEditable(), WAIT, "editable")
    return widget


def _saved(editor: Any, what: str) -> None:  # noqa: ANN401
    wait_until(lambda: editor.sync is not None and editor.sync.idle, WAIT, what, lambda: editor.line())


def _gesture(layer: Any, name: str, act: Any) -> None:  # noqa: ANN401
    """One edit command, as a QGIS tool makes one."""
    layer.beginEditCommand(name)
    act()
    layer.endEditCommand()


def test_the_review_lines_from_drawing_to_confirm_in_qgis(
    qgis_app: Any,
    server: dict[str, Any],
    project: Any,
    tmp_path: Path,  # noqa: ANN401
) -> None:
    """A fault drawn with QGIS's own edit (one command, one change-set, its row the server's), Undo and Redo by QGIS's
    own stack (the server's history), a field the server keeps refused at once and put back, the Run, Accept and the
    next row, a native Delete is Wrong (the row stays, rejected), a reshape the server refuses put back, Split by the
    plugin's tool, a lock taken and given back, and ✓ Confirm with the open suggestions taken in."""
    from field44.editing.tools import LineTool
    from field44.layers.crs import pixel_crs
    from field44.layers.workcopy import SID
    from qgis.core import QgsCategorizedSymbolRenderer, QgsFeature, QgsGeometry, QgsPointXY
    from qgis.gui import QgsMapCanvas

    dock = _dock(server, project)
    _fresh_map(dock, tmp_path, "lines")
    widget = _editor(dock, "faults", "lines")
    editor, layer = widget.editor, widget.editor.layer
    assert layer.crs() == pixel_crs() and isinstance(layer.renderer(), QgsCategorizedSymbolRenderer)
    assert "[" not in widget.tabs.tabText(0) and not dock.panel.cards["review"].edit_line.isVisibleTo(dock.panel)

    def rows() -> dict[int, Any]:
        return {f["id"]: f for f in editor.features()}

    rev = editor.sync.rev
    drawn = QgsFeature(layer.fields())
    drawn.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(60.0, -96.0), QgsPointXY(120.0, -96.0),
                                                  QgsPointXY(180.5, -96.25)]))  # fmt: skip
    _gesture(layer, "add", lambda: layer.addFeature(drawn))
    wait_until(lambda: any(f["properties"]["role"] == "drawn" for f in rows().values()), WAIT, "the drawn line saved",
               lambda: f"{editor.line()} {widget.said.text()}")  # fmt: skip
    _saved(editor, "saved")
    assert editor.sync.rev == rev + 1 and not layer.isModified() and layer.undoStack().canUndo()
    assert all(f.attribute(SID) is not None for f in layer.getFeatures()), "the local feature became the server's row"
    (line_id,) = [sid for sid, f in rows().items() if f["properties"]["role"] == "drawn"]

    layer.undoStack().undo()  # Ctrl+Z: the server's Undo
    wait_until(lambda: line_id not in rows() and editor.sync.idle, WAIT, "undone on the server")
    layer.undoStack().redo()  # Ctrl+Shift+Z: the server's Redo
    wait_until(lambda: line_id in rows() and editor.sync.idle, WAIT, "redone on the server")
    assert editor.sync.rev == rev + 3

    fid = editor.fid(line_id)
    _gesture(layer, "kind", lambda: layer.changeAttributeValue(fid, layer.fields().indexOf("kind"), "rejected"))
    wait_until(lambda: widget.said.isVisibleTo(widget) and widget.said.text(), WAIT, "the edit refused at once")
    assert rows()[line_id]["properties"]["kind"] == "line" and editor.sync.rev == rev + 3, "nothing was sent"

    card = dock.panel.cards["review"]
    wait_until(lambda: card.run_button.isEnabled(), WAIT, "the Run offered once a line is drawn")
    card.run_button.click()
    wait_until(lambda: widget.current.suggestion and editor.sync.idle, WAIT, "the Run's suggestions read",
               lambda: f"{dock.panel.model.steps[0].job}; {dock.error.text()}")  # fmt: skip
    first, second = (r.id for r in widget.current.suggestion[:2])
    widget.choose(first, "suggestion")
    widget.act("accept")
    assert widget.chosen() == [second], "the next row is chosen at once"
    wait_until(lambda: rows()[first]["properties"]["role"] == "accepted" and editor.sync.idle, WAIT, "accepted")

    target = editor.fid(second)
    layer.selectByIds([target])
    _gesture(layer, "delete", layer.deleteSelectedFeatures)  # F14: Delete is Wrong
    wait_until(lambda: second in rows() and rows()[second]["properties"]["role"] == "rejected" and editor.sync.idle,
               WAIT, "deleted means Wrong: the row stays, rejected")  # fmt: skip

    rejected_fid = editor.fid(second)
    shape = layer.getFeature(rejected_fid).geometry().asWkt()
    moved = QgsGeometry.fromPolylineXY([QgsPointXY(10.0, -10.0), QgsPointXY(40.0, -40.0)])
    widget.say("")
    _gesture(layer, "move", lambda: layer.changeGeometry(rejected_fid, moved))
    wait_until(lambda: widget.said.text() and editor.sync.idle, WAIT, "the server refuses to reshape a rejected line")
    assert layer.getFeature(editor.fid(second)).geometry().asWkt() == shape, "put back from its before-image"

    canvas = QgsMapCanvas()
    canvas.setDestinationCrs(pixel_crs())
    canvas.resize(400, 300)
    canvas.setExtent(layer.extent())
    taken: list[Any] = []
    tool = LineTool(canvas, layer, 1, lambda ids, x, y: taken.append((ids, x, y)))
    missed: list[bool] = []
    tool.missed.connect(lambda: missed.append(True))
    tool.pick(QgsPointXY(2.0, -188.0))
    assert missed and not taken, "a click far from every line takes none"
    tool.pick(QgsPointXY(120.0, -96.0))
    assert taken and taken[0][1:] == (120.0, -96.0)
    (cut,) = taken[0][0]
    assert rows()[cut]["properties"]["role"] != "rejected"
    before = len(rows())
    editor.decide([{"op": {"type": "split", "id": cut, "x": taken[0][1], "y": taken[0][2]}}])
    wait_until(lambda: len(rows()) == before + 1 and editor.sync.idle, WAIT, "split in two")

    view = dict(dock.map.blocks["faults"])
    locked = {**view, "drafts": {"lines": {**view["drafts"]["lines"], "locked": True}}}
    editor.on_view(locked)
    assert layer.readOnly() and not layer.isEditable() and editor.line() == dock.words().t("plugin.sync.locked")
    editor.on_view({**view, "drafts": {"lines": {**view["drafts"]["lines"], "locked": False}}})
    assert layer.isEditable() and not layer.readOnly()

    assert widget.open_suggestions()
    asked: list[Any] = []
    dock.ask_open = lambda w: asked.append(w.open_suggestions()) or "take"
    dock.panel.confirm_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "the faults confirmed",
               lambda: f"{dock.panel.model.chip}; {dock.error.text()}; {editor.line()}")  # fmt: skip
    assert asked and not widget.open_suggestions(), "the open suggestions were taken in first"
    layer_id = layer.id()
    dock.close_map()
    assert project.mapLayer(layer_id) is None, "the working copy left the project with the map"


def test_the_readings_from_run_to_confirm_in_qgis(
    qgis_app: Any,
    server: dict[str, Any],
    project: Any,
    tmp_path: Path,  # noqa: ANN401
) -> None:
    """Stage 0 and 1 Run from the panel; a reading added with the panel's azimuth and dip, turned by its field (as
    QGIS's Rotate Point Symbols writes it); Reviewed and the next; Review all; ✓ Confirm."""
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY

    dock = _dock(server, project)
    _fresh_map(dock, tmp_path, "readings")
    panel = _panel(dock, "strikes")
    runs = [sid for sid, c in panel.cards.items() if c.run_button.isVisibleTo(panel)]
    assert len(runs) == 2, runs
    for step in runs:  # Stage 0, then Stage 1
        wait_until(lambda s=step: dock.panel.cards[s].run_button.isEnabled(), WAIT, f"{step} offered")
        dock.panel.cards[step].run_button.click()
        wait_until(lambda s=step: any(c.id == s and c.job is not None and c.job.state == "done"
                                      for c in dock.panel.model.steps), WAIT, f"{step} ran")  # fmt: skip
    widget = _editor(dock, "strikes", "readings")
    editor, layer = widget.editor, widget.editor.layer
    wait_until(lambda: editor.sync.idle and editor.sync.rev == dock.map.blocks["strikes"]["drafts"]["readings"]["rev"],
               WAIT, "the Runs' readings read")  # fmt: skip
    renderer = layer.renderer()
    assert renderer is not None and renderer.categories()[0].symbol().symbolLayerCount() == 2, "a strike-and-dip sign"

    def rows() -> dict[int, Any]:
        return {f["id"]: f for f in editor.features()}

    widget.azimuth.setValue(120.0)
    widget.dip.setValue(40.0)
    before = set(rows())
    point = QgsFeature(layer.fields())
    point.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(128.0, -90.0)))
    _gesture(layer, "add", lambda: layer.addFeature(point))
    wait_until(lambda: set(rows()) - before and editor.sync.idle, WAIT, "the reading saved",
               lambda: f"{editor.line()} {widget.said.text()}")  # fmt: skip
    (made,) = set(rows()) - before
    assert (rows()[made]["properties"]["azimuth_deg"], rows()[made]["properties"]["dip_deg"]) == (120.0, 40.0)

    fid = editor.fid(made)
    _gesture(layer, "turn", lambda: layer.changeAttributeValue(fid, layer.fields().indexOf("azimuth_deg"), 200.0))
    wait_until(lambda: rows()[made]["properties"]["azimuth_deg"] == 200.0 and editor.sync.idle, WAIT, "turned")
    editor.select([made])
    widget.review_next()
    wait_until(lambda: rows()[made]["properties"]["reviewed"] and editor.sync.idle, WAIT, "reviewed")
    widget.review_all()
    wait_until(lambda: all(f["properties"]["reviewed"] for f in rows().values()) and editor.sync.idle, WAIT, "all")
    assert widget.next_unreviewed() is None and "[" not in widget.progress.text()
    dock.panel.confirm_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "the readings confirmed",
               lambda: f"{dock.panel.model.chip}; {dock.error.text()}")  # fmt: skip
    dock.close_map()


# ---- P5.3: restore, the map frame and the polygons -------------------------------------------------------------------


def _upload(dock: Any, tmp_path: Path, name: str) -> str:  # noqa: ANN401
    """A sheet of its own uploaded and opened (nothing confirmed)."""
    from qgis.PyQt.QtGui import QColor, QImage

    image = QImage(256, 192, QImage.Format.Format_RGB32)
    image.fill(QColor(210, 180, 140))
    stamp = time.time_ns()
    for i in range(8):
        image.setPixelColor(i, 2, QColor((stamp >> (8 * i)) & 255, 9, 0))
    for y in range(96, 192):  # two halves of other inks: more than one polygon
        for x in range(0, 256, 2):
            image.setPixelColor(x, y, QColor(90, 140, 200))
    path = tmp_path / f"{name}.png"
    assert image.save(str(path))
    made = dock.server.client.upload(str(path))
    map_id = str(made["map"]["map_id"])
    dock.load_library(more=False)
    wait_until(lambda: map_id in {r.map_id for r in dock.library.rows}, WAIT, "the sheet listed")
    _open(dock, map_id)
    return map_id


def _ran(dock: Any, step: str) -> None:  # noqa: ANN401
    """Press the step's ▶ Run in the open panel and wait until its job is done."""
    wait_until(
        lambda: dock.panel.cards[step].run_button.isEnabled(), WAIT, f"{step} offered", lambda: dock.error.text()
    )
    dock.panel.cards[step].run_button.click()
    wait_until(lambda: any(s.id == step and s.job is not None and s.job.state == "done" for s in dock.panel.model.steps),
               WAIT, f"{step} ran", lambda: f"{[(s.id, s.job) for s in dock.panel.model.steps]}; {dock.error.text()}")  # fmt: skip


def test_restore_s_picture_and_the_map_frame_s_areas_in_qgis(
    qgis_app: Any,
    server: dict[str, Any],
    project: Any,
    tmp_path: Path,  # noqa: ANN401
) -> None:
    """Restore: the switch on holds ✓ Confirm back (the server's gate) until the Run; the restored picture is a raster
    the viewer shows; confirmed. The map frame: its Run, an area added by a drawn ring and the corner removed (each one
    change-set; the outline read again), Fill in asked and sent, an Undo through the panel; ✓ Confirm."""
    dock = _dock(server, project)
    _upload(dock, tmp_path, "restore-frame")
    panel = _panel(dock, "restore")
    card = panel.cards["restore"]
    next(c for c in card.controls if c.setting.kind == "bool").widget.setChecked(True)
    panel.confirm_button.click()
    gate = dock.words().t("restore.confirm.restore_first")
    assert panel.confirm_line.text() == gate and panel.model.chip != "confirmed", "held back by the told gate"
    _ran(dock, "restore")
    viewer = wait_until(lambda: dock.editor_widgets.get("restore:viewer"), WAIT, "the restore viewer")
    wait_until(lambda: "picture:restore" in viewer.editor.rasters() and viewer.editor.shown() == "picture:restore",
               WAIT, "the restored picture shown")  # fmt: skip
    raster = dock.map.rasters_of("restore")["picture:restore"]
    assert raster.isValid() and "[" not in viewer.combo.currentText()
    viewer.editor.show(None)
    assert viewer.editor.shown() is None and not dock.map.is_visible(raster)
    dock.panel.confirm_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "restore confirmed", lambda: dock.error.text())

    _panel(dock, "frame")
    _ran(dock, "mask")
    widget = wait_until(lambda: dock.editor_widgets.get("mask"), WAIT, "the mask's editor", lambda: dock.error.text())
    editor = widget.editor
    wait_until(lambda: editor.sync.idle and editor.sync.rev == dock.map.blocks["frame"]["drafts"]["mask"]["rev"],
               WAIT, "the Run's mask read")  # fmt: skip
    rev = editor.sync.rev

    def outline() -> Any:  # noqa: ANN401
        return dock.map.layer("frame", "mask_outline")

    first = wait_until(outline, WAIT, "the outline read").id()  # its id: QGIS deletes the layer once replaced
    assert widget.fill("erase", ask=False)  # Clear: nothing is map frame
    wait_until(lambda: editor.sync.idle and editor.sync.rev == rev + 1, WAIT, "cleared", lambda: widget.said.text())
    assert widget.area("add", [[20.0, -20.0], [200.0, -20.0], [200.0, -170.0], [20.0, -170.0]])
    wait_until(
        lambda: editor.sync.idle and editor.sync.rev == rev + 2, WAIT, "the area saved", lambda: widget.said.text()
    )
    wait_until(lambda: outline() is not None and outline().id() != first and outline().featureCount() == 1, WAIT,
               "the outline read again")  # fmt: skip
    assert widget.area("erase", [[50.0, -50.0], [80.0, -50.0], [80.0, -80.0]])
    wait_until(lambda: editor.sync.idle and editor.sync.rev == rev + 3, WAIT, "a part removed")
    dock.panel.undo.emit("frame", "mask", False)  # the panel's Undo: the server's
    wait_until(lambda: editor.sync.idle and editor.sync.rev == rev + 4, WAIT, "undone")
    dock.panel.confirm_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "the frame confirmed",
               lambda: f"{dock.panel.model.chip}; {dock.error.text()}")  # fmt: skip
    name = dock.map.name
    project.removeMapLayer(raster.id())  # the person removes the restored picture: QGIS deletes it ...
    assert "picture:restore" not in dock.map.rasters_of("restore")
    dock.close_map()  # ... and the map still closes (it called the deleted layer: a bug hunt of 2026-12-16)
    assert dock.map is None and project.layerTreeRoot().findGroup(name) is None


def test_the_polygons_from_levels_to_confirmed_classes_in_qgis(
    qgis_app: Any,
    server: dict[str, Any],
    project: Any,
    tmp_path: Path,  # noqa: ANN401
) -> None:
    """Stage 1's level rasters follow the pick; Stages 2 and 3; the borders with QGIS's own vertex edit (one gesture
    one change-set), a border drawn by hand refused and put back, Slice, Merge (offered once the server's dry run says
    they merge), Cut; the legend confirmed as empty; the classes: no matching symbol assigned, Review all, ✓ Confirm."""
    from qgis.core import QgsFeature, QgsGeometry, QgsPointXY

    dock = _dock(server, project)
    _fresh_map(dock, tmp_path, "polygons")
    panel = _panel(dock, "polygons")
    _ran(dock, "levels")
    levels = wait_until(lambda: dock.editor_widgets.get("levels:level_rasters"), WAIT, "the level viewer")
    wait_until(lambda: levels.editor.shown() is not None, WAIT, "the picked level shown",
               lambda: str(levels.editor.rasters()))  # fmt: skip
    picked = next(s for s in dock.panel.model.steps if s.id == "levels").picks[0].value
    assert levels.editor.shown() == f"labels:{picked}:polygons" and "[" not in levels.combo.currentText()
    _ran(dock, "cleanup")
    _ran(dock, "vectorize")
    widget = wait_until(lambda: dock.editor_widgets.get("arcs"), WAIT, "the borders' editor", lambda: dock.error.text())
    editor, arcs = widget.editor, None
    arcs = wait_until(lambda: editor.layer is not None and editor.layer.isEditable() and editor.layer, WAIT, "editable")
    assert project.topologicalEditing(), "a junction moves on every border there"

    def areas() -> Any:  # noqa: ANN401
        return widget.polygons()

    wait_until(lambda: areas() is not None and areas().featureCount() >= 1, WAIT, "the areas read")
    # The working copy is editable as soon as it opens; its first read fills it after (the sync idle once it has).
    wait_until(lambda: editor.sync.idle and arcs.featureCount() >= 1, WAIT, "the borders read", lambda: editor.line())
    rev = editor.sync.rev
    longest = max(arcs.getFeatures(), key=lambda f: len(f.geometry().asPolyline()))
    line = longest.geometry().asPolyline()
    a, b = line[0], line[1]
    inserted = [line[0], QgsPointXY((a.x() + b.x()) / 2, (a.y() + b.y()) / 2), *line[1:]]
    _gesture(arcs, "vertex", lambda: arcs.changeGeometry(longest.id(), QgsGeometry.fromPolylineXY(inserted)))
    wait_until(lambda: editor.sync.idle and editor.sync.rev == rev + 1, WAIT, "the vertex saved",
               lambda: f"{editor.line()} {widget.said.text()}")  # fmt: skip
    drawn = QgsFeature(arcs.fields())
    drawn.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(1.0, -1.0), QgsPointXY(5.0, -5.0)]))
    count = arcs.featureCount()
    _gesture(arcs, "add", lambda: arcs.addFeature(drawn))
    use = dock.words().t("plugin.ed.use_slice")
    wait_until(lambda: widget.said.text() == use, WAIT, "a drawn border refused", lambda: widget.said.text())
    assert arcs.featureCount() == count and editor.sync.rev == rev + 1, "put back, nothing sent"

    n = areas().featureCount()
    big = max(areas().getFeatures(), key=lambda f: f.geometry().area())
    box = big.geometry().boundingBox()
    cx = round(box.center().x(), 2) + 0.25
    areas().removeSelection()
    assert widget.slice([[cx, box.yMaximum() + 3.0], [cx, box.yMinimum() - 3.0]])
    wait_until(lambda: editor.sync.idle and areas() is not None and areas().featureCount() == n + 1, WAIT, "sliced",
               lambda: f"{editor.line()} {widget.said.text()}")  # fmt: skip
    ids = sorted(f["fid_server"] for f in areas().getFeatures())
    pair = {int(big["fid_server"]), max(ids)}
    areas().selectByIds([f.id() for f in areas().getFeatures() if f["fid_server"] in pair])
    wait_until(lambda: widget.buttons["merge"].isEnabled(), WAIT, "the dry run says they merge",
               lambda: widget.said.text())  # fmt: skip
    assert widget.merge()
    wait_until(lambda: editor.sync.idle and areas() is not None and areas().featureCount() == n, WAIT, "merged")
    assert widget.cut([[20.0, -20.0], [40.0, -20.0], [40.0, -40.0], [20.0, -40.0]])
    wait_until(lambda: editor.sync.idle and areas() is not None and areas().featureCount() == n + 1, WAIT, "cut",
               lambda: f"{editor.line()} {widget.said.text()}")  # fmt: skip
    assert "[" not in widget.site.text() and "[" not in widget.buttons["merge"].text()

    legend = _panel(dock, "legend")
    legend.empty_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "no legend", lambda: dock.error.text())
    _panel(dock, "polygons")
    classes = wait_until(lambda: dock.editor_widgets.get("assignments"), WAIT, "the classes' editor")
    wait_until(lambda: classes.polygons() is not None and classes.rows, WAIT, "the polygons read")
    layer = classes.polygons()
    layer.selectByIds([next(layer.getFeatures()).id()])
    before = classes.editor.sync.rev
    assert classes.assign(None)
    wait_until(lambda: classes.editor.sync.idle and classes.editor.sync.rev == before + 1, WAIT, "assigned",
               lambda: classes.said.text())  # fmt: skip
    wait_until(lambda: any(a.assignment == "none" for a in classes.rows), WAIT, "read again", lambda: str(classes.rows))
    assert classes.review_all()
    wait_until(lambda: classes.editor.sync.idle and classes.editor.sync.rev == before + 2, WAIT, "reviewed")
    assert "[" not in classes.counts.text() and "[" not in classes.inspector.text()
    dock.panel.confirm_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "the polygons confirmed",
               lambda: f"{dock.panel.model.chip}; {dock.error.text()}")  # fmt: skip
    assert panel is not None
    dock.close_map()
    assert not project.topologicalEditing(), "the person's own topological editing put back"


def test_a_dense_sheets_borders_working_copy_is_written_opened_and_patched_in_time(
    qgis_app: Any, project: Any, tmp_path: Path
) -> None:  # noqa: ANN401
    """Check 14 on the plugin's own path (C8 P5.3's performance line; the prototype passed it for QGIS alone): the
    working copy of a dense sheet's borders (60,000 lines, a million vertices, as the server's arcs layer reads) is
    written by the task, opened, and a reply's 50 rows patched through the provider; its areas (20,000 polygons)
    open read-only from their GeoJSON file. The times go to the log; the bounds are generous (a loaded host)."""
    import random

    from field44.core import features
    from field44.layers.factory import vector_layer
    from field44.layers.workcopy import LayerCopy, open_gpkg, write_gpkg

    rng = random.Random(14)
    spec = {"name": "arcs", "geometry": "LineString", "draft": "borders", "style": {"roles": ["border"]},
            "edits": {"draft": "borders", "shape": "vertices", "geometry": {"vertices": ["move", "insert", "delete"]}}}  # fmt: skip
    rows = []
    for i in range(60_000):
        x0, y0 = rng.uniform(0, 20_000), -rng.uniform(0, 20_000)
        line = [[round(x0 + k * 1.5, 2), round(y0 - (k % 3) * 0.75, 2)] for k in range(16 + (i % 3))]
        rows.append({"type": "Feature", "id": i + 1, "geometry": {"type": "LineString", "coordinates": line},
                     "properties": {"left": i % 997 + 1, "right": i % 991 + 2, "kind": "arc", "origin": "model",
                                    "edited": False, "reviewed": False, "role": "border"}})  # fmt: skip
    collection = {"features": rows}
    assert sum(len(r["geometry"]["coordinates"]) for r in rows) >= 1_000_000
    t0 = time.perf_counter()
    path = write_gpkg(tmp_path / "arcs.0.gpkg", collection, spec)
    written = time.perf_counter() - t0
    t0 = time.perf_counter()
    layer = open_gpkg(path, "arcs")
    project.addMapLayer(layer)
    copy = LayerCopy(layer, "arcs")
    opened = time.perf_counter() - t0
    assert layer.featureCount() == 60_000 and len(copy.index) == 60_000
    patch = [
        {**rows[i], "geometry": {"type": "LineString", "coordinates": [[1.0, -1.0], [2.0, -2.0]]}} for i in range(50)
    ]
    t0 = time.perf_counter()
    copy.apply({"arcs": {"upsert": patch, "delete": []}})
    patched = time.perf_counter() - t0
    assert layer.getFeature(copy.index[1]).geometry().asWkt().startswith("LineString (1 -1")
    cells = []
    for i in range(20_000):
        x, y = (i % 140) * 140.0, -(i // 140) * 140.0
        cells.append({"type": "Feature", "id": i + 1, "geometry": {"type": "Polygon", "coordinates": [[
            [x, y], [x + 140, y], [x + 140, y - 140], [x, y - 140], [x, y]]]},
            "properties": {"polygon_id": i + 1, "assignment": "unclassified", "top": [[1, 0.5]]}})  # fmt: skip
    t0 = time.perf_counter()
    areas = vector_layer(features.write({"features": cells}, tmp_path / "areas.0.geojson"), "areas")
    project.addMapLayer(areas)
    read = time.perf_counter() - t0
    assert areas.featureCount() == 20_000
    said = f"check 14 (plugin): write {written:.2f} s, open {opened:.2f} s, patch 50 {patched:.3f} s, areas 20k {read:.2f} s"
    named = os.environ.get("FIELD44_TEST_SERVER", "")
    if named:  # beside the run's log (the tier keeps /work/results)
        (Path(named).parent / "results" / "check14.txt").write_text(said + "\n", encoding="utf-8")
    assert opened < 5.0 and patched < 2.0 and read < 10.0 and written < 60.0


# ---- P5.4: the legend -------------------------------------------------------------------------------------------------


def _legend_image(tmp_path: Path) -> Path:
    """A small legend image: two swatches, each with its text bar."""
    from qgis.PyQt.QtGui import QColor, QImage

    image = QImage(120, 80, QImage.Format.Format_RGB32)
    image.fill(QColor(255, 255, 255))
    for top, ink in ((10, QColor(190, 120, 110)), (40, QColor(120, 150, 180))):
        for y in range(top, top + 12):
            for x in range(10, 30):
                image.setPixelColor(x, y, ink)
            for x in range(40, 100):
                image.setPixelColor(x, y, QColor(60, 60, 60))
    path = tmp_path / "legend.png"
    assert image.save(str(path))
    return path


def test_the_legend_from_its_areas_to_its_confirmed_tree_in_qgis(
    qgis_app: Any,
    server: dict[str, Any],
    project: Any,
    tmp_path: Path,  # noqa: ANN401
) -> None:
    """A legend file added (its picture streamed beside the sheet); Stage 1's area drawn; Stage 2's descriptions and
    symbols drawn on their two layers (one draft, one queue), Link, a native Delete undone by Ctrl+Z on the other
    layer's stack, Clear and its one Undo; the entries' class, text and Reviewed from the inspector, Review all; Stage
    3's Run, then the tree: a drop the vocabulary refuses never leaves the widget, a group, an entry moved into it, a
    field set, an age bracket, a new entry with an uploaded symbol, the boxes on the picture; ✓ Confirm legend."""
    from qgis.PyQt.QtGui import QColor, QImage

    dock = _dock(server, project)
    _upload(dock, tmp_path, "legend")
    dock.upload_legend(str(_legend_image(tmp_path)))
    picture = wait_until(lambda: dock.map.picture("legend"), WAIT, "the legend picture streamed",
                         lambda: dock.error.text())  # fmt: skip
    assert picture.isValid() and dock.legend_remove_button.isVisibleTo(dock)
    origin = next(p for p in dock.map.frame["pictures"] if p["id"] == "legend")["origin_plane"][0]
    assert picture.extent().xMinimum() == origin > 0, "the legend image lies beside the sheet in the plane"

    def plane(box: list[int]) -> list[float]:
        x0, y0, x1, y1 = box
        return [origin + x0, -y1, origin + x1, -y0]

    _panel(dock, "legend")
    areas = _editor(dock, "legend", "areas")
    assert not dock.panel.cards["locate"].edit_line.isVisibleTo(dock.panel), "drawn here, not on the website"
    rev = areas.editor.sync.rev
    assert areas.add_box(plane([4, 4, 110, 70]))
    wait_until(lambda: areas.editor.sync.idle and areas.editor.sync.rev == rev + 1 and areas.editor.features(), WAIT,
               "the area saved", lambda: areas.said.text())  # fmt: skip
    box = areas.editor.features()[0]["geometry"]["coordinates"][0]
    assert min(x for x, _ in box) == origin + 4, "the server's box, back in the plane"

    pairs = _editor(dock, "legend", "symbols")
    editor = pairs.editor
    symbols, descriptions = editor.layer_of("symbols"), editor.layer_of("descriptions")
    assert descriptions is not None and descriptions.isEditable(), "one draft, two layers"
    made: dict[str, list[int]] = {"symbols": [], "descriptions": []}
    for name, boxes in (("descriptions", ([40, 10, 100, 22], [40, 40, 100, 52])),
                        ("symbols", ([10, 10, 30, 22], [10, 40, 30, 52]))):  # fmt: skip
        for b in boxes:
            before = {f["id"] for f in editor.features(name)}
            assert pairs.add_box(plane(b), name)
            wait_until(lambda n=name, k=before: {f["id"] for f in editor.features(n)} - k and editor.sync.idle, WAIT,
                       f"a {name} box saved", lambda: pairs.said.text())  # fmt: skip
            made[name] += sorted({f["id"] for f in editor.features(name)} - before)
    for s, d in zip(made["symbols"], made["descriptions"]):
        editor.select([s], "symbols")
        assert pairs.link(d)
        wait_until(lambda s=s, d=d: editor.sync.idle and any(f["id"] == s and f["properties"]["description_id"] == d
                                                              for f in editor.features("symbols")), WAIT, "linked")  # fmt: skip
    rev = editor.sync.rev
    editor.select([made["descriptions"][1]], "descriptions")
    assert pairs.delete_selected("descriptions")  # a native Delete: one gesture
    wait_until(lambda: editor.sync.idle and editor.sync.rev == rev + 1, WAIT, "deleted")
    assert len(editor.features("descriptions")) == 1
    symbols.undoStack().undo()  # Ctrl+Z on the OTHER layer of the draft: the draft's one history
    wait_until(lambda: editor.sync.idle and len(editor.features("descriptions")) == 2, WAIT, "undone on the server")
    pairs.ask = lambda: True
    assert pairs.clear()
    wait_until(lambda: editor.sync.idle and not editor.features("symbols"), WAIT, "cleared", lambda: dock.error.text())
    wait_until(lambda: pairs.clear_buttons["undo"].isVisibleTo(pairs), WAIT, "the clearing's Undo offered")
    pairs.move_clear("undo")
    wait_until(lambda: editor.sync.idle and len(editor.features("symbols")) == 2, WAIT, "the clearing undone",
               lambda: dock.error.text())  # fmt: skip

    entries = _editor_widget(dock, "review")
    wait_until(lambda: len([e for e in entries.entries if e.complete]) == 2, WAIT, "the entries read",
               lambda: str(entries.entries))  # fmt: skip
    first = entries.entries[0].symbol_id
    entries.choose(first)
    # Each gesture is one change-set, nothing between them: the replies' revs, counted, not the editor's rev read now
    # (the clearing's Undo moved the review draft too, and this editor learns that on its next poll).
    answers: list[int] = []
    entries.editor.answered.connect(lambda reply: answers.append(int(reply.get("rev") or 0)))
    assert entries.set_class("polygon") and entries.editor.sync is not None
    wait_until(lambda: entries.editor.sync.idle and entries.entries[0].cls == "polygon", WAIT, "the class set")
    assert entries.set_text("Sands and clays")
    wait_until(lambda: entries.entries[0].text == "Sands and clays" and entries.editor.sync.idle, WAIT, "the text")
    entries.review_next()
    wait_until(lambda: entries.entries[0].reviewed and entries.editor.sync.idle, WAIT, "reviewed")
    assert entries.chosen() == [entries.entries[1].symbol_id], "the next entry chosen"
    assert entries.review_all()
    wait_until(lambda: all(e.reviewed for e in entries.entries) and entries.editor.sync.idle, WAIT, "all reviewed")
    assert len(answers) == 4 and answers == list(range(answers[0], answers[0] + 4)), answers
    assert entries.editor.sync.rev == answers[-1] and "[" not in entries.heading.text()
    assert entries.list.item(0).icon() is not None

    _ran(dock, "tree")
    tree = _editor_widget(dock, "tree")
    wait_until(lambda: any(n.kind == "entry" for n in tree.model.by_key.values()), WAIT, "the tree read",
               lambda: tree.said.text())  # fmt: skip
    assert tree.model.parents_of("entry") == ("section", "group"), "the vocabulary tells the parents"
    rocks = next(n for n in tree.model.by_key.values() if n.key == "section:rocks")
    entry = next(n for n in tree.model.by_key.values() if n.kind == "entry" and n.props.get("cls") == "polygon")
    rev = tree.editor.sync.rev
    assert not tree.drop([entry.id], entry.id), "an entry into itself never leaves the widget"
    assert tree.said.text() == dock.words().t("plugin.tree.no_drop") and tree.editor.sync.rev == rev
    tree.select([rocks.id])
    assert tree.add_group("Kolyma series", "series")
    group = wait_until(lambda: next((n for n in tree.model.by_key.values() if n.kind == "group"
                                     and n.props.get("label") == "Kolyma series"), None), WAIT, "the group added",
                       lambda: tree.said.text())  # fmt: skip
    assert tree.drop([entry.id], group.id)
    wait_until(lambda: tree.model.by_id[entry.id].parent == group.key and tree.editor.sync.idle, WAIT, "moved")
    tree.select([entry.id])
    assert "lithology" in tree.controls and tree.set_values({"lithology": "sands"})
    wait_until(lambda: (tree.model.by_id[entry.id].props.get("fields") or {}).get("lithology") == "sands", WAIT,
               "the field set", lambda: tree.said.text())  # fmt: skip
    tree.select([rocks.id])
    assert tree.add_interval("J", "J")
    wait_until(lambda: any(n.kind == "interval" for n in tree.model.by_key.values()) and tree.editor.sync.idle, WAIT,
               "the bracket added", lambda: tree.said.text())  # fmt: skip
    image = QImage(20, 12, QImage.Format.Format_RGB32)
    image.fill(QColor(30, 200, 10))
    symbol_file = tmp_path / "symbol.png"
    assert image.save(str(symbol_file))
    from field44.core import tree as tr

    tree.select([group.id])
    assert tree.add_entry("polygon", tr.symbol_upload(symbol_file.read_bytes()), "Gravels")
    wait_until(lambda: any(n.props.get("text") == "Gravels" for n in tree.model.by_key.values()) and tree.model.images,
               WAIT, "the new entry with its own symbol", lambda: tree.said.text())  # fmt: skip
    assert tree.boxes is not None and tree.boxes.featureCount() >= 2, "the entries' boxes on the picture"
    assert tree.boxes.extent().xMinimum() >= origin
    tree.mode.setCurrentIndex(1)  # as printed: the entries flat
    assert tree.items.rowCount() == sum(1 for n in tree.model.by_key.values() if n.kind == "entry")
    tree.mode.setCurrentIndex(0)
    dock.panel.confirm_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "the legend confirmed",
               lambda: f"{dock.panel.model.chip}; {dock.error.text()}")  # fmt: skip
    dock.close_map()


def _editor_widget(dock: Any, name: str) -> Any:  # noqa: ANN401 - an editor's widget whose editor sends ops alone
    widget = wait_until(lambda: dock.editor_widgets.get(name), WAIT, f"the {name} editor", lambda: dock.error.text())
    wait_until(lambda: widget.editor.sync is not None, WAIT, f"the {name} editor open")
    return widget


# ---- P5.5: georeferencing ---------------------------------------------------------------------------------------------


def test_the_control_points_and_the_earth_view_in_qgis(
    qgis_app: Any,
    server: dict[str, Any],
    project: Any,
    tmp_path: Path,  # noqa: ANN401
) -> None:
    """Stage 1's Run answered by the tier's stand-in worker; Stage 2's points seeded as the site seeds them; a pair
    moved with QGIS's own edit (``move_image``), its role and note set from the form (one ``set_point``), a pair added
    (a click and its Earth place typed) and deleted natively, Ctrl+Z; Stage 2's Run; ✓ Confirm; the Earth view (Web
    Mercator, the basemap, the registered panel, the pairs' two places), the confirmed layers on the Earth, and back to
    Sheet view, editing there."""
    from field44.layers.crs import pixel_crs
    from qgis.core import QgsGeometry, QgsPointXY

    if not server.get("map_id3"):
        pytest.skip("the tier's server has no georeferencing map (an older run_qgis)")
    dock = _dock(server, project)
    _open(dock, server["map_id3"])
    _restore_off(dock)
    step = _run_first(dock, "frame")
    wait_until(lambda: any(s.id == step and s.job is not None and s.job.state == "done" for s in dock.panel.model.steps),
               WAIT, "the map frame's Run")  # fmt: skip
    dock.panel.confirm_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "the frame confirmed", lambda: dock.error.text())
    panel = _panel(dock, "georeferencing")
    assert not panel.cards["investigate"].edit_line.isVisibleTo(panel), "Stage 1 edits nothing: no website line"
    _ran(dock, "investigate")
    widget = _editor(dock, "georeferencing", "points")
    editor, layer = widget.editor, widget.editor.layer
    wait_until(lambda: len(widget.points) == 6 and editor.sync.idle, WAIT, "the points seeded",
               lambda: f"{widget.said.text()} {dock.error.text()}")  # fmt: skip
    wait_until(lambda: len(editor.features()) == 6, WAIT, "the working copy holds the seeded points",
               lambda: f"{editor.line()} {layer.featureCount()} {editor.sync.rev} {[p.id for p in widget.points]} "
                       f"{dock.log.lines()[-12:]}")  # fmt: skip
    assert layer.crs() == pixel_crs()
    rev = editor.sync.rev
    first = widget.points[0]
    fid = editor.fid(first.id)
    _gesture(layer, "move", lambda: layer.changeGeometry(fid, QgsGeometry.fromPointXY(QgsPointXY(12.5, -14.0))))
    wait_until(lambda: editor.sync.idle and editor.sync.rev == rev + 1 and any(
        p.id == first.id and (p.col, p.row) == (12.5, 14.0) for p in widget.points), WAIT, "moved",
        lambda: widget.said.text())  # fmt: skip
    widget.choose(first.id)
    assert widget.set_fields({"role": "check", "note": "manual check"})
    wait_until(lambda: editor.sync.idle and editor.sync.rev == rev + 2 and any(
        p.id == first.id and p.role == "check" and p.note == "manual check" for p in widget.points), WAIT,
        "one set_point", lambda: widget.said.text())  # fmt: skip
    before = {p.id for p in widget.points}
    assert widget.add_pair(60.0, -70.0, 37.4, 55.55)
    wait_until(lambda: {p.id for p in widget.points} - before and editor.sync.idle, WAIT, "a pair added",
               lambda: widget.said.text())  # fmt: skip
    (added,) = {p.id for p in widget.points} - before
    editor.select([added])
    assert widget.delete()
    wait_until(lambda: added not in {p.id for p in widget.points} and editor.sync.idle, WAIT, "deleted")
    layer.undoStack().undo()  # Ctrl+Z: the server's Undo
    wait_until(lambda: added in {p.id for p in widget.points} and editor.sync.idle, WAIT, "undone")
    assert "[" not in widget.summary.text() and widget.stale.isVisibleTo(widget), "the points changed: Run again"
    _ran(dock, "localize")
    wait_until(lambda: widget.panels and widget.stats.text(), WAIT, "the result's statistics")
    assert "[" not in widget.stats.text()
    dock.panel.confirm_button.click()
    wait_until(lambda: dock.panel.model.chip == "confirmed", WAIT, "georeferencing confirmed",
               lambda: f"{dock.panel.model.chip}; {dock.error.text()}")  # fmt: skip

    widget.earth()
    earth = dock.map.earth
    assert earth.active and project.crs().authid() == "EPSG:3857" and not dock.map.group.itemVisibilityChecked()
    assert {"basemap", "points:reference", "points:predicted", "points:links"} <= set(earth.layers)
    assert earth.layers["points:reference"].featureCount() == 7
    raster = wait_until(lambda: next((x for n, x in earth.layers.items() if n.startswith("panel:")), None), WAIT,
                        "the registered panel", lambda: dock.error.text())  # fmt: skip
    assert raster.isValid() and raster.crs().isValid() and raster.crs() != pixel_crs()
    wait_until(lambda: str(((dock.map.frame or {}).get("earth") or {}).get("state")) == "confirmed", WAIT,
               "the frame on the Earth")  # fmt: skip
    widget.refresh()
    assert widget.views["confirmed"].isEnabled()
    widget.confirmed()
    confirmed = wait_until(lambda: [x for n, x in earth.layers.items() if n.startswith("confirmed:")], WAIT,
                           "the confirmed layers", lambda: dock.error.text())  # fmt: skip
    assert all(x.isValid() and x.crs().isValid() and x.crs() != pixel_crs() for x in confirmed)
    widget.sheet_view()
    assert not earth.active and project.crs() == pixel_crs() and dock.map.group.itemVisibilityChecked()
    assert layer.isEditable(), "editing stays in Sheet view"
    dock.close_map()
