# field44, the QGIS plugin of a field44 server. Copyright (C) 2026 Vladislav Balabaev.
# SPDX-License-Identifier: GPL-2.0-or-later
"""The plugin's settings a person may change (C5.7): the language (as QGIS, Russian, English: it takes effect the next
time the plugin starts) and how the sheet is read (as the server says, streamed, downloaded whole: from the next map
opened). The server's address and the key are the sign-in's; the working folder lives in the QGIS profile."""

from __future__ import annotations

from qgis.PyQt.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QVBoxLayout, QWidget

from ..core.words import Words
from ..settings import RASTER_MODES, Settings

__all__ = ["SettingsDialog"]


class SettingsDialog(QDialog):
    """The settings (the module docstring); ``accept`` stores them."""

    def __init__(self, settings: Settings, words: Words, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle(words.t("plugin.settings.title"))
        self.language = QComboBox()
        for value, label in (("follow", words.t("plugin.lang.follow")), ("ru", "Русский"), ("en", "English")):
            self.language.addItem(label, value)
        self.language.setCurrentIndex(max(0, self.language.findData(settings.language)))
        self.raster = QComboBox()
        for mode in RASTER_MODES:
            self.raster.addItem(words.t(f"plugin.settings.raster.{mode}"), mode)
        self.raster.setCurrentIndex(max(0, self.raster.findData(settings.raster_mode)))
        form = QFormLayout()
        form.addRow(words.t("plugin.settings.language"), self.language)
        form.addRow(words.t("plugin.settings.raster"), self.raster)
        note = QLabel(words.t("plugin.settings.note"))
        note.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def accept(self) -> None:
        """Store the choices, then close."""
        self.settings.language = str(self.language.currentData())
        self.settings.raster_mode = str(self.raster.currentData())
        super().accept()
