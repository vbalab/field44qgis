# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The map list (C4.9's first tab): the account's map sheets under their places, a page at a time, with a search over
what is loaded, ``Open``, ``More…`` (the next page, at the server's paging) and ``Upload a sheet…``."""

from __future__ import annotations

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.library import Library, MapRow, grouped, search
from ..core.words import Words

__all__ = ["MapsTab"]

_ROW = Qt.ItemDataRole.UserRole


class MapsTab(QWidget):
    """The map list (the module docstring)."""

    open_map = pyqtSignal(str, str)  # map id, name
    more = pyqtSignal()
    refresh = pyqtSignal()
    upload = pyqtSignal()

    def __init__(self, words: Words, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.words = words
        self.library = Library.empty()
        self.find = QLineEdit()
        self.find.setPlaceholderText(words.t("plugin.maps.search"))
        self.find.textChanged.connect(self._draw)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemDoubleClicked.connect(self._open_item)
        self.empty = QLabel(words.t("plugin.maps.empty"))
        self.open_button = QPushButton(words.t("plugin.maps.open"))
        self.open_button.clicked.connect(lambda: self._open_item(self.tree.currentItem()))
        self.more_button = QPushButton(words.t("plugin.maps.more"))
        self.more_button.clicked.connect(self.more.emit)
        self.refresh_button = QPushButton(words.t("plugin.maps.refresh"))
        self.refresh_button.clicked.connect(self.refresh.emit)
        self.upload_button = QPushButton(words.t("plugin.maps.upload"))
        self.upload_button.clicked.connect(self.upload.emit)
        buttons = QHBoxLayout()
        for b in (self.open_button, self.more_button, self.refresh_button, self.upload_button):
            buttons.addWidget(b)
        layout = QVBoxLayout(self)
        layout.addWidget(self.find)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.empty)
        layout.addLayout(buttons)
        self._draw()

    def set_library(self, library: Library) -> None:
        """Show ``library`` (the pages read so far)."""
        self.library = library
        self._draw()

    def _draw(self) -> None:
        rows = search(self.library.rows, self.find.text())
        self.tree.clear()
        for group, found in grouped(rows, self.library.groups):
            head = QTreeWidgetItem([group.name or "—"])
            for row in found:
                item = QTreeWidgetItem([row.name])
                item.setData(0, _ROW, row.map_id)
                item.setToolTip(0, f"{row.place}\n{row.width_px} × {row.height_px} px".strip())
                head.addChild(item)
            self.tree.addTopLevelItem(head)
            head.setExpanded(True)
        self.empty.setVisible(not self.library.rows)
        self.more_button.setEnabled(self.library.next is not None)

    def rows(self) -> list[MapRow]:
        """The rows loaded (for the tests and the dock)."""
        return list(self.library.rows)

    def _open_item(self, item: QTreeWidgetItem | None) -> None:
        if item is None:
            return
        map_id = item.data(0, _ROW)
        if map_id:
            self.open_map.emit(str(map_id), item.text(0))
