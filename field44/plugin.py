# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The plugin as QGIS sees it: ``initGui`` adds one action (Plugins › field44, and a toolbar button) that shows the
dock, and signs in again with the key a past session left in QGIS's authentication database; ``unload`` takes all of
it away: the dock, the action, the open map's layers and grant, every task still going."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon

from .compat import QAction
from .core.words import Words
from .log import Log
from .net.tasks import TaskRegistry
from .settings import Settings
from .ui.dock import Field44Dock

__all__ = ["Field44Plugin"]

_ICON = Path(__file__).with_name("icon.svg")


class Field44Plugin:
    """The plugin (the module docstring).

    Args:
        iface: QGIS's interface.
    """

    def __init__(self, iface: Any) -> None:  # noqa: ANN401 - QgisInterface
        self.iface = iface
        self.action: QAction | None = None
        self.dock: Field44Dock | None = None
        self.tasks = TaskRegistry()
        self.log = Log()
        self.settings = Settings()

    def initGui(self) -> None:  # noqa: N802 - QGIS's name
        """Add the action and the dock (hidden until asked for)."""
        words = Words(self.settings.effective_language())
        self.action = QAction(QIcon(str(_ICON)), words.t("plugin.dock"), self.iface.mainWindow())
        self.action.setObjectName("field44Show")
        self.action.triggered.connect(self.show)
        self.iface.addPluginToMenu(words.t("plugin.name"), self.action)
        self.iface.addToolBarIcon(self.action)
        self.dock = Field44Dock(self.iface, self.settings, self.log, self.tasks, QgsProject.instance())
        self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        self.dock.hide()
        self.dock.restore()

    def show(self) -> None:
        """Show the dock."""
        if self.dock is not None:
            self.dock.show()
            self.dock.raise_()

    def unload(self) -> None:
        """Take everything away (the module docstring)."""
        if self.dock is not None:
            self.dock.shutdown()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None
        self.tasks.cancel_all()
        if self.action is not None:
            words = Words(self.settings.effective_language())
            self.iface.removePluginMenu(words.t("plugin.name"), self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action = None
