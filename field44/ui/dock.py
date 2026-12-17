# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The dock: the shell around the blocks (C4.9), and the one place that wires the plugin's parts together.

Its top line says who is signed in where (or offers to sign in), and holds Sign out and «Copy diagnostics»; under it,
one card when the plugin cannot work with the server (too old, or the server is: C5.9), a banner when the server
announced the end of this plugin's version, and the last error in words (code, the server's sentence, what to do).
Two tabs: **Maps**, the list (:class:`~field44.ui.tree.MapsTab`), and **Map**, the open map: its blocks with their
chips, the open block's generic panel (:class:`~field44.ui.panel.BlockPanel`) and under it the editor of each layer
the plugin edits (:mod:`field44.ui.editors`), a status line, «Open on the website» and «Download…». A ✓ Confirm waits
for the editors' edits to be saved, and with suggestions still open asks first (take them in, leave them out, or
not now), as the site does.

Sign-in (C5.6): the dialog's key goes straight into QGIS's authentication database; the plugin keeps only the
configuration's id, then reads the server (``core.session.connect``). A key QGIS stored but the server refuses, or one
issued for another program, is removed again. Sign-out ends the open map's grant, removes the key from QGIS and the
working copies from the profile.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote

from qgis.core import Qgis, QgsProject
from qgis.PyQt.QtCore import QT_VERSION_STR, Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (
    QApplication,
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..auth.keys import KeyStore
from ..auth.signin import SignInDialog
from ..compat import exec_dialog
from ..core import review as rv
from ..core.errors import describe
from ..core.library import PAGE, Library
from ..core.panel import block_model
from ..core.session import ServerState, WrongClient
from ..core.version import PLUGIN_TOO_OLD, PLUGIN_VERSION
from ..core.words import Words
from ..geoved_client import ApiError, new_key
from ..layers.crs import BarFilter, pixel_crs
from ..log import Log
from ..net.tasks import TaskRegistry
from ..session.map import MapSession
from ..session.server import ServerSession
from ..settings import Settings
from .download import DownloadDialog
from .editors import ReviewLinesWidget, editor_widget
from .panel import BlockPanel
from .settings_dialog import SettingsDialog
from .tree import MapsTab
from .upload import FILE_FILTER, FolderDialog, upload

__all__ = ["Field44Dock"]

_BLOCK = Qt.ItemDataRole.UserRole


class Field44Dock(QDockWidget):
    """The dock (the module docstring).

    Args:
        iface: QGIS's interface (None in a test without the desktop: no message bar, no new project).
        settings: The plugin's settings.
        log: The log.
        tasks: Where the work runs.
        project: The project.
        parent: The parent widget.
    """

    def __init__(
        self,
        iface: Any,  # noqa: ANN401 - QgisInterface
        settings: Settings,
        log: Log,
        tasks: TaskRegistry,
        project: QgsProject,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.settings, self.log, self.tasks, self.project, self.iface = settings, log, tasks, project, iface
        self.keys = KeyStore()
        self.server: ServerSession | None = None
        self.map: MapSession | None = None
        self.panel: BlockPanel | None = None
        #: The open block's editor widgets, by their layer's name.
        self.editor_widgets: dict[str, Any] = {}
        #: Asks the Confirm question with suggestions open: "take", "leave" or None (cancel); a test answers it.
        self.ask_open = self._ask_open
        self.library = Library.empty()
        self._hidden: list[Any] = []
        self._before: tuple[Any, str] | None = None
        words = self.words()
        self.setWindowTitle(words.t("plugin.dock"))
        self.setObjectName("field44Dock")
        body = QWidget()
        self.who = QLabel(words.t("plugin.not_signed_in"))
        self.sign_button = QPushButton(words.t("plugin.signin.again"))
        self.sign_button.clicked.connect(lambda: self.sign_in_or_out())
        self.diag_button = QPushButton(words.t("plugin.diagnostics"))
        self.diag_button.clicked.connect(lambda: self.copy_diagnostics())
        self.settings_button = QPushButton(words.t("plugin.settings.title"))
        self.settings_button.clicked.connect(lambda: exec_dialog(SettingsDialog(self.settings, self.words(), self)))
        top = QHBoxLayout()
        top.addWidget(self.who, 1)
        top.addWidget(self.sign_button)
        top.addWidget(self.settings_button)
        top.addWidget(self.diag_button)
        self.card = QLabel()
        self.card.setWordWrap(True)
        self.card.setVisible(False)
        self.banner = QLabel()
        self.banner.setWordWrap(True)
        self.banner.setVisible(False)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.error.setVisible(False)
        self.tabs = QTabWidget()
        self.maps = MapsTab(words)
        self.maps.open_map.connect(self.open_map)
        self.maps.more.connect(lambda: self.load_library(more=True))
        self.maps.refresh.connect(lambda: self.load_library(more=False))
        self.maps.upload.connect(lambda: self.upload_sheet())
        self.tabs.addTab(self.maps, words.t("plugin.maps.tab"))
        self.map_tab = QWidget()
        self.map_name = QLabel(words.t("plugin.map.none"))
        self.block_list = QListWidget()
        self.block_list.currentItemChanged.connect(lambda item, _prev: self._select(item))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.status_line = QLabel()
        self.website_button = QPushButton(words.t("plugin.map.website"))
        self.website_button.clicked.connect(lambda: self.open_website(""))
        self.download_button = QPushButton(words.t("plugin.map.download"))
        self.download_button.clicked.connect(lambda: self.download())
        self.legend_add_button = QPushButton()
        self.legend_add_button.clicked.connect(lambda: self.upload_legend())
        self.legend_remove_button = QPushButton()
        self.legend_remove_button.clicked.connect(lambda: self.remove_legend())
        actions = QHBoxLayout()
        actions.addWidget(self.website_button)
        actions.addWidget(self.download_button)
        actions.addWidget(self.legend_add_button)
        actions.addWidget(self.legend_remove_button)
        map_layout = QVBoxLayout(self.map_tab)
        map_layout.addWidget(self.map_name)
        map_layout.addWidget(self.block_list)
        map_layout.addWidget(self.scroll, 3)
        map_layout.addWidget(self.status_line)
        map_layout.addLayout(actions)
        self.tabs.addTab(self.map_tab, words.t("plugin.map.tab"))
        layout = QVBoxLayout(body)
        layout.addLayout(top)
        layout.addWidget(self.card)
        layout.addWidget(self.banner)
        layout.addWidget(self.error)
        layout.addWidget(self.tabs, 1)
        self.setWidget(body)
        self._map_buttons()

    # ---- words, errors ----------------------------------------------------------------------------------------------

    def words(self) -> Words:
        """The words in the person's language (the server's once signed in)."""
        lang = self.settings.effective_language()
        missing = lambda key: self.log.warning(f"no words for {key}")  # noqa: E731 - a one-line callback
        if self.server is None:
            return Words(lang, missing=missing)
        return self.server.words(lang, missing=missing)

    def show_error(self, error: BaseException) -> None:
        """Say ``error`` in words (code, the server's sentence, what to do) and log it with its request id."""
        said = describe(error, self.words())
        self.log.error(f"{said.code}: {said.detail}", request_id=said.request_id)
        self.error.setText("\n".join(x for x in (said.headline, said.detail, said.advice) if x))
        self.error.setVisible(True)
        if isinstance(error, ApiError) and error.code == "upgrade_required":
            self._card_too_old(str(error.extra.get("minimum", "")))
        self._check_sunset()

    def _clear_error(self) -> None:
        self.error.setVisible(False)

    def _card_too_old(self, minimum: str) -> None:
        sent = self.server.client.client if self.server is not None else f"qgis/{PLUGIN_VERSION}"
        words = self.words()
        text = words.t("plugin.update.text", minimum=minimum, version=sent.partition("/")[2])
        self.card.setText(f"{words.t('plugin.update.title')}\n{text}")
        self.card.setVisible(True)
        self.tabs.setEnabled(False)

    def _check_sunset(self) -> None:
        when = "" if self.server is None else self.server.transport.sunset
        self.banner.setText(self.words().t("plugin.deprecated", date=when) if when else "")
        self.banner.setVisible(bool(when))

    # ---- sign-in ----------------------------------------------------------------------------------------------------

    def restore(self) -> None:
        """Sign in again with the configuration a past session left (QGIS restarted), when there is one."""
        cfg = self.settings.authcfg
        if cfg and self.keys.exists(cfg):
            self._connect(self.settings.server, cfg, fresh=False)

    def sign_in_or_out(self) -> None:
        """The top line's button."""
        if self.server is not None:
            self.sign_out()
            return
        dialog = SignInDialog(self.words(), self.settings.server, self)
        if not exec_dialog(dialog):
            return
        address = dialog.address()
        try:
            cfg = self.keys.store(address, dialog.take_key())
        except (ValueError, RuntimeError) as err:
            self.log.error(f"storing the key: {err}")
            self.error.setText(self.words().t("plugin.signin.store_failed"))
            self.error.setVisible(True)
            return
        self.sign_in(address, cfg)

    def sign_in(self, address: str, authcfg: str) -> None:
        """Sign in to ``address`` with the key the configuration ``authcfg`` holds (stored just now)."""
        self._connect(address, authcfg, fresh=True)

    def _connect(self, address: str, authcfg: str, *, fresh: bool) -> None:
        server = ServerSession(address, authcfg)
        self.who.setText(self.words().t("plugin.signin.checking"))

        def done(state: ServerState) -> None:
            self.server = server
            self.settings.server = address
            self.settings.authcfg = authcfg
            self._signed_in(state)

        def failed(error: BaseException) -> None:
            self.who.setText(self.words().t("plugin.not_signed_in"))
            if fresh:
                self.keys.remove(authcfg)  # a key the server refused is not kept
            if isinstance(error, WrongClient):
                self.error.setText(self.words().t("plugin.signin.wrong_client", client=error.client or "?"))
                self.error.setVisible(True)
                return
            self.show_error(error)

        server.sign_in(self.tasks, done=done, failed=failed)

    def _signed_in(self, state: ServerState) -> None:
        words = self.words()
        self.sign_button.setText(words.t("plugin.signout"))
        host = self.server.base_url if self.server is not None else ""
        self.who.setText(words.t("plugin.signed_in", user=state.username or "?", server=host))
        self._clear_error()
        if not state.verdict.ok:
            if state.verdict.state == PLUGIN_TOO_OLD:
                self._card_too_old(state.verdict.minimum)
            else:
                self.card.setText(words.t("plugin.server_old.text", missing=", ".join(state.verdict.missing)))
                self.card.setVisible(True)
                self.tabs.setEnabled(False)
            return
        self.card.setVisible(False)
        self.tabs.setEnabled(True)
        self.log.info(f"signed in to {host} as {state.username} (plugin {PLUGIN_VERSION})")
        self.load_library(more=False)

    def sign_out(self) -> None:
        """End the open map, forget the key (QGIS's database), delete the working copies."""
        self.close_map()
        self.tasks.cancel_all()
        cfg = self.settings.authcfg
        self.keys.remove(cfg)
        self.settings.authcfg = ""
        self.server = None
        self.library = Library.empty()
        self.maps.set_library(self.library)
        shutil.rmtree(self.settings.work_dir(), ignore_errors=True)
        words = self.words()
        self.who.setText(words.t("plugin.not_signed_in"))
        self.sign_button.setText(words.t("plugin.signin.again"))
        self.card.setVisible(False)
        self.tabs.setEnabled(True)

    # ---- the map list -----------------------------------------------------------------------------------------------

    def load_library(self, *, more: bool) -> None:
        """Read the first page of the list again, or (``more``) its next page."""
        if self.server is None:
            return
        api = self.server.client
        cursor = self.library.next if more else None
        if more and cursor is None:
            return
        base = self.library if more else Library.empty()

        def run(_task: Any) -> Any:  # noqa: ANN401 - a page
            return api.library_maps(query={"limit": PAGE, "cursor": cursor})

        def read(page: Any) -> None:  # noqa: ANN401 - run's
            self.library = base.add_page(page)
            self.maps.set_library(self.library)

        self.tasks.start("field44: the map list", run, done=read, failed=self.show_error)

    def upload_sheet(self, path: str | None = None, folder_id: str | None = None, *, ask: bool = True) -> None:
        """Upload a sheet (asking the file and the folder unless given), then show it in the list and open it."""
        if self.server is None:
            return
        api = self.server.client
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, self.words().t("plugin.upload.title"), "", FILE_FILTER)
            if not path:
                return
        chosen = Path(path)

        def go(folder: str | None) -> None:
            def done(result: dict[str, Any]) -> None:
                m = result.get("map") or {}
                key = "plugin.upload.duplicate" if result.get("state") == "duplicate" else "plugin.upload.done"
                self.status_line.setText(self.words().t(key, name=str(m.get("name") or chosen.name)))
                self.load_library(more=False)
                if m.get("map_id"):
                    self.open_map(str(m["map_id"]), str(m.get("name") or chosen.name))

            upload(api, self.tasks, chosen, folder, done=done, failed=self.show_error)

        if not ask:
            go(folder_id)
            return

        def folders(answer: Any) -> None:  # noqa: ANN401 - GET /folders
            dialog = FolderDialog(self.words(), list(answer.get("folders") or ()), self)
            if exec_dialog(dialog):
                go(dialog.folder_id())

        self.tasks.start("field44: folders", lambda _t: api.folders_list(), done=folders, failed=self.show_error)

    # ---- the open map -----------------------------------------------------------------------------------------------

    def _map_buttons(self) -> None:
        on = self.map is not None
        self.website_button.setEnabled(on)
        self.download_button.setEnabled(on)
        self.legend_add_button.setVisible(on)
        pictured = on and self.legend_picture() is not None
        if on:  # the server's words: there are none before a map is open
            words = self.words()
            self.legend_add_button.setText(words.t("pages.mp.legend_replace" if pictured else "pages.mp.legend_add"))
            self.legend_add_button.setToolTip(words.t("pages.mp.legend_hint"))
            self.legend_remove_button.setText(words.t("pages.mp.legend_remove"))
        self.legend_remove_button.setVisible(pictured)

    def legend_picture(self) -> Mapping[str, Any] | None:
        """The picture beside the sheet the open map's frame names (a separate legend image), or None."""
        pictures = (self.map.frame or {}).get("pictures") if self.map is not None else None
        return next((p for p in pictures or () if isinstance(p, Mapping) and p.get("id") != "sheet"), None)

    def upload_legend(self, path: str | None = None) -> None:
        """Add (or replace) the map's legend file: the server clears the Legend block's unconfirmed rows and reads
        the image instead of the sheet; the picture is streamed beside the sheet once the frame names it."""
        if self.map is None or self.server is None:
            return
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self, self.words().t("pages.mp.legend_add"), "", FILE_FILTER)
            if not path:
                return
        chosen = Path(path)
        api, map_id, session = self.server.client, self.map.map_id, self.map
        self.status_line.setText(self.words().t("pages.mp.legend_uploading", name=chosen.name))

        def run() -> Any:  # noqa: ANN401 - the server's answer
            files = {"file": (chosen.name, chosen.read_bytes())}
            return api.maps_legend_image_add(map_id, files=files, idempotency_key=new_key())

        session.act("legend file", run, done=lambda _r: self.status_line.setText(""))

    def remove_legend(self, *, ask: bool = True) -> None:
        """Use the sheet's legend again (asked first: the Legend block's unconfirmed rows are cleared)."""
        if self.map is None or self.server is None:
            return
        words = self.words()
        if ask:
            answer = QMessageBox.question(self, words.t("pages.mp.legend_remove"), words.t("pages.mp.legend_remove_q"))
            if answer != QMessageBox.StandardButton.Yes:
                return
        api, map_id = self.server.client, self.map.map_id
        self.map.act("legend file", lambda: api.maps_legend_image_remove(map_id))

    def _enter_sheet_view(self) -> bool:
        """Make room for Sheet view (C1.2 rule 5): with other layers in the project, ask first; a new project, or the
        other layers hidden and the old system kept, to restore when the map is closed. False: the person declined."""
        root = self.project.layerTreeRoot()
        others = list(root.children())
        if others:
            answer = QMessageBox.question(
                self,
                self.words().t("plugin.dock"),
                self.words().t("plugin.map.other_layers"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            )
            if answer == QMessageBox.StandardButton.Cancel:
                return False
            if answer == QMessageBox.StandardButton.Yes:
                if self.iface is not None:
                    if not self.iface.newProject(True):
                        return False
                else:
                    self.project.clear()
            else:
                self._before = (self.project.crs(), self.project.ellipsoid())
                for node in others:
                    if node.itemVisibilityChecked():
                        node.setItemVisibilityChecked(False)
                        self._hidden.append(node)
        if self.iface is not None:
            BarFilter(self.iface.messageBar())
        return True

    def open_map(self, map_id: str, name: str) -> None:
        """Open ``map_id``: close the one open (one map in Sheet view at a time), then Sheet view, the sheet, the
        blocks."""
        if self.server is None or self.server.state is None:
            return
        self.close_map()
        if not self._enter_sheet_view():
            return
        mode = self.settings.raster_mode
        if mode == "auto":
            mode = self.server.state.raster_mode
        session = MapSession(
            self.server,
            self.tasks,
            self.log,
            self.settings.work_dir(),
            map_id,
            name,
            raster_mode=mode,
            project=self.project,
            words=self.words,
            poll_floor_s=self.settings.poll_floor_s,
        )
        session.map_changed.connect(self._map_view)
        session.block_changed.connect(self._block_view)
        session.failed.connect(self.show_error)
        session.status.connect(lambda key: self.status_line.setText(self.words().t(key) if key else ""))
        session.replace_needed.connect(self._replace)
        session.editor_ready.connect(self._editor_ready)
        session.notice.connect(self.status_line.setText)
        session.frame_changed.connect(lambda _f: self._map_buttons())
        self.map = session
        self.map_name.setText(name)
        self.tabs.setCurrentWidget(self.map_tab)
        self._map_buttons()
        self._clear_error()
        session.open()
        api = self.server.client
        self.tasks.start("field44: opened", lambda _t: api.maps_opened(map_id), hidden=True)

    def close_map(self) -> None:
        """Close the open map: its layers leave, the project's old system and hidden layers come back."""
        if self.map is not None:
            self.map.close()
            self.map = None
        self.block_list.clear()
        self.panel = None
        self.editor_widgets = {}
        self.scroll.takeWidget()
        self.map_name.setText(self.words().t("plugin.map.none"))
        for node in self._hidden:
            node.setItemVisibilityChecked(True)
        self._hidden = []
        if self._before is not None:
            crs, ellipsoid = self._before
            self.project.setCrs(crs)
            self.project.setEllipsoid(ellipsoid)
            self._before = None
        self._map_buttons()

    def _map_view(self, view: Mapping[str, Any]) -> None:
        if self.server is None or self.server.state is None:
            return
        words = self.words()
        chips = view.get("blocks") or {}
        current = self.block_list.currentItem()
        chosen = current.data(_BLOCK) if current is not None else None
        self.block_list.blockSignals(True)
        self.block_list.clear()
        for block in self.server.state.blocks:
            state = str((chips.get(block) or {}).get("state", ""))
            item = QListWidgetItem(
                f"{words.first(f'block.{block}', default=block)} · {words.first(f'kit.status.{state}', default=state)}"
            )
            item.setData(_BLOCK, block)
            self.block_list.addItem(item)
            if block == chosen:
                self.block_list.setCurrentItem(item)
        self.block_list.blockSignals(False)
        self._map_buttons()
        self._check_sunset()

    def _select(self, item: QListWidgetItem | None) -> None:
        if item is None or self.map is None:
            return
        block = str(item.data(_BLOCK))
        if block != self.map.open_block:
            self.editor_widgets = {}
            self._place()
        self.map.select_block(block)

    def select_block(self, block: str) -> None:
        """Open ``block``'s panel (as a click in the list does)."""
        for i in range(self.block_list.count()):
            item = self.block_list.item(i)
            if item is not None and item.data(_BLOCK) == block:
                self.block_list.setCurrentItem(item)
                return
        if self.map is not None:
            self.map.select_block(block)

    def _block_view(self, block: str, view: Mapping[str, Any]) -> None:
        if self.map is None or self.server is None or self.server.state is None or block != self.map.open_block:
            return
        entry = self.server.state.blocks.get(block) or {"id": block}
        model = block_model(entry, view, self.words())
        if self.panel is not None and self.panel.model.id == block and self.panel.update_model(model):
            return
        panel = BlockPanel(model, self.words())
        session = self.map
        panel.run.connect(self._run)
        panel.stop.connect(session.stop)
        panel.agent_stop.connect(session.stop_agent)
        panel.pick.connect(session.pick)
        panel.confirm.connect(self.confirm)
        panel.undo.connect(lambda b, d, redo: session.undo(b, d, redo=redo))
        panel.website.connect(lambda b, s: self.open_website(b))
        self.panel = panel
        self._place()

    def _place(self) -> None:
        """The panel and the editors under it, in the scroll area."""
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        if self.panel is not None:
            layout.addWidget(self.panel)
        for widget in self.editor_widgets.values():
            layout.addWidget(widget)
        layout.addStretch(1)
        self.scroll.takeWidget()
        self.scroll.setWidget(box)

    def _editor_ready(self, block: str, kind: str, editor: Any) -> None:  # noqa: ANN401 - a LayerEditor
        """An editor's layer is open: its widget under the panel."""
        if self.map is None or block != self.map.open_block:
            return
        widget = editor_widget(kind, editor, self.words(), self.iface, self.map)
        widget.sheet = self.map.sheet
        website = getattr(widget, "website", None)
        if website is not None:
            website.connect(self.open_website)
        self.editor_widgets[editor.name] = widget
        self._place()

    def _run(self, block: str, step: str, settings: Any) -> None:  # noqa: ANN401 - a Run's settings
        """▶ Run: a step's own job, or the agent its catalogue entry names."""
        if self.map is None:
            return
        found = next((s for s in self.panel.model.steps if s.id == step), None) if self.panel is not None else None
        if found is not None and found.agent is not None:
            self.map.run_agent(block, step)
        else:
            self.map.run(block, step, settings)

    def _ask_open(self, widget: ReviewLinesWidget) -> str | None:
        """The site's question when suggestions are still open at ✓ Confirm."""
        words, block, n = self.words(), widget.block, widget.open_suggestions()
        box = QMessageBox(self)
        box.setWindowTitle(words.t(f"{block}.confirm_dlg.title"))
        box.setText(words.t(f"{block}.confirm_dlg.body", n=n))
        box.setInformativeText(words.t(f"{block}.confirm_dlg.undo"))
        take = box.addButton(words.t(f"{block}.confirm_dlg.take", n=n), QMessageBox.ButtonRole.AcceptRole)
        leave = box.addButton(words.t(f"{block}.confirm_dlg.leave", n=n), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        exec_dialog(box)
        clicked = box.clickedButton()
        return "take" if clicked == take else "leave" if clicked == leave else None

    def confirm(self, block: str, settings: Any = None, empty: bool = False) -> None:  # noqa: ANN401 - settings
        """✓ Confirm (the module docstring)."""
        if self.map is None:
            return
        lines = next((w for w in self.editor_widgets.values() if isinstance(w, ReviewLinesWidget)), None)
        if lines is not None and not empty and lines.open_suggestions():
            answer = self.ask_open(lines)
            if answer is None:
                return
            if answer == "take" and not lines.editor.decide(rv.decision("accept_all", [])):
                return
        self._confirm_saved(block, settings, empty, tries=150)

    def _confirm_saved(self, block: str, settings: Any, empty: bool, *, tries: int) -> None:  # noqa: ANN401
        if self.map is None:
            return
        busy = [w for w in self.editor_widgets.values() if getattr(w.editor, "sync", None) is not None
                and not w.editor.sync.idle]  # fmt: skip
        if busy and tries > 0:
            self.status_line.setText(busy[0].editor.line())
            QTimer.singleShot(200, lambda: self._confirm_saved(block, settings, empty, tries=tries - 1))
            return
        self.map.confirm(block, settings=settings, empty=empty)

    def _replace(self, block: str, step: str, settings: Any, extra: Any) -> None:  # noqa: ANN401 - signal values
        """A Run would replace hand work: keep it, or replace it too (only that when keeping is refused)."""
        if self.map is None:
            return
        words = self.words()
        box = QMessageBox(self)
        box.setWindowTitle(words.t("plugin.dock"))
        box.setText(words.t("plugin.panel.replace"))
        keep = None
        if not (isinstance(extra, Mapping) and extra.get("keep_refused")):
            keep = box.addButton(words.t("plugin.panel.keep"), QMessageBox.ButtonRole.AcceptRole)
        overwrite = box.addButton(words.t("plugin.panel.overwrite"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        exec_dialog(box)
        clicked = box.clickedButton()
        if keep is not None and clicked == keep:
            self.map.run(block, step, settings, replace="keep")
        elif clicked == overwrite:
            self.map.run(block, step, settings, replace="overwrite")

    def open_website(self, block: str) -> None:
        """Open the map (or one of its blocks) on the website, in the person's browser."""
        if self.server is None or self.map is None:
            return
        path = f"/map/{quote(self.map.map_id)}" + (f"/{quote(block)}" if block else "")
        QDesktopServices.openUrl(QUrl(self.server.base_url + path))

    def download(self) -> DownloadDialog | None:
        """The download dialog of the open map."""
        if self.server is None or self.map is None:
            return None
        dialog = DownloadDialog(
            self.server.client,
            self.tasks,
            self.words(),
            self.map.map_id,
            self.map.name,
            self.settings.work_dir(),
            self.project,
            self,
            on_earth=str(((self.map.frame or {}).get("earth") or {}).get("state")) == "confirmed",
        )
        dialog.show()
        return dialog

    def shutdown(self) -> None:
        """Stop everything the dock started (the plugin unloads): the open map closed, every task's outcome dropped."""
        self.close_map()
        self.tasks.cancel_all()

    # ---- diagnostics ------------------------------------------------------------------------------------------------

    def diagnostics(self) -> str:
        """Versions, the server's capabilities and the last log lines, redacted (C5.7)."""
        state = None if self.server is None else self.server.state
        facts = {
            "plugin": PLUGIN_VERSION,
            "qgis": Qgis.version(),
            "qt": QT_VERSION_STR,
            "server": None if self.server is None else self.server.base_url,
            "capabilities": None if state is None else dict(state.capabilities),
            "verdict": None if state is None else state.verdict._asdict(),
            "pixel_crs_valid": pixel_crs().isValid(),
        }
        return json.dumps(facts, ensure_ascii=False, indent=1, default=str) + "\n\n" + "\n".join(self.log.lines())

    def copy_diagnostics(self) -> None:
        """Copy :meth:`diagnostics` to the clipboard."""
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.diagnostics())
        self.status_line.setText(self.words().t("plugin.diagnostics.copied"))
